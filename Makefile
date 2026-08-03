.PHONY: test test-backend test-scraper build local-bot local-sweep deploy

test: test-backend test-scraper

test-backend:
	cd vo-ss-backend && pytest

test-scraper:
	cd vo-ss-scrapper && pytest

build:
	sam build

local-bot: build
	sam local invoke BotHandler -e events/telegram_message.json \
		--parameter-overrides "BotToken=$(BOT_TOKEN) WebhookSecretToken=$(WEBHOOK_SECRET_TOKEN)"

local-sweep: build
	sam local invoke Sweep -e events/eventbridge_event.json \
		--parameter-overrides "BotToken=$(BOT_TOKEN) WebhookSecretToken=$(WEBHOOK_SECRET_TOKEN)"

deploy: build
	sam deploy --guided
