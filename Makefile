# Fly.io deployment. Runbook and background: docs/deploy-fly.md
#
#   make fly-init      one-off: create apps, volumes and secrets (safe to re-run)
#   make fly-deploy    deploy db -> api -> web
#   make fly-api       redeploy just the API (also fly-db, fly-web)
#
# Override names if "geoalert-ner-*" is taken on Fly (and edit the three fly.toml files):
#   make fly-init DB_APP=myname-db API_APP=myname-api WEB_APP=myname-web

DB_APP  ?= geoalert-ner-siri-db
API_APP ?= geoalert-ner-siri-api
WEB_APP ?= geoalert-ner-siri-web

# --ha=false: one Machine per app. The API runs an in-process scheduler and owns a volume;
# the DB owns a volume. A second Machine would double-ingest / fail to mount.
DEPLOY := fly deploy --ha=false

.PHONY: help fly-whoami fly-init fly-deploy fly-db fly-api fly-web fly-status fly-logs

help:
	@grep -E '^# +make ' Makefile | sed 's/^# *//'

fly-whoami:
	@fly auth whoami

# Idempotent: skips anything that already exists. Secrets are only generated on the FIRST run,
# because POSTGRES_PASSWORD cannot be read back from Fly and the API's DATABASE_URL must match.
# Optional: export OPENWEATHER_API_KEY=... before running to set it too.
fly-init: fly-whoami
	@fly apps list 2>/dev/null | grep -qw $(DB_APP) || fly apps create $(DB_APP)
	@fly apps list 2>/dev/null | grep -qw $(API_APP) || fly apps create $(API_APP)
	@fly apps list 2>/dev/null | grep -qw $(WEB_APP) || fly apps create $(WEB_APP)
	@fly volumes list -a $(DB_APP)  2>/dev/null | grep -q pgdata    || fly volumes create pgdata    --size 1 --region sin -a $(DB_APP) -y
	@fly volumes list -a $(API_APP) 2>/dev/null | grep -q api_state || fly volumes create api_state --size 1 --region sin -a $(API_APP) -y
	@if fly secrets list -a $(API_APP) 2>/dev/null | grep -q DATABASE_URL; then \
	    echo "Secrets already set; leaving them alone."; \
	else \
	    DBPW=$$(openssl rand -hex 24); \
	    fly secrets set --stage -a $(DB_APP) POSTGRES_PASSWORD="$$DBPW"; \
	    fly secrets set --stage -a $(API_APP) \
	        DATABASE_URL="postgresql+asyncpg://geoalert:$$DBPW@$(DB_APP).internal:5432/geoalert" \
	        JWT_SECRET_KEY="$$(openssl rand -base64 48 | tr -d '/+=\n')" \
	        CORS_ORIGINS="https://$(WEB_APP).fly.dev" \
	        SMS_PROVIDER="mock" \
	        $${OPENWEATHER_API_KEY:+OPENWEATHER_API_KEY="$$OPENWEATHER_API_KEY"}; \
	fi

fly-db:
	$(DEPLOY) -c deploy/fly-db/fly.toml -a $(DB_APP)

fly-api:
	$(DEPLOY) -a $(API_APP)

fly-web:
	cd frontend && $(DEPLOY) -a $(WEB_APP)

# The API's release command runs migrations, so Postgres must be accepting connections first.
fly-deploy: fly-db
	@echo "Waiting for Postgres to initialise..."; sleep 25
	$(MAKE) fly-api
	$(MAKE) fly-web

fly-status:
	@for a in $(DB_APP) $(API_APP) $(WEB_APP); do echo "== $$a"; fly status -a $$a; done

fly-logs:
	fly logs -a $(API_APP)
