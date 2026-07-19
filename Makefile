.PHONY: test build local-bot local-monitor deploy

test:
	pytest

build:
	sam build

local-bot: build
	sam local invoke BotHandler -e events/telegram_message.json \
		--parameter-overrides "BotToken=$(BOT_TOKEN) WebhookSecretToken=$(WEBHOOK_SECRET_TOKEN)"

local-monitor: build
	sam local invoke DailyMonitor -e events/eventbridge_event.json \
		--parameter-overrides "BotToken=$(BOT_TOKEN) WebhookSecretToken=$(WEBHOOK_SECRET_TOKEN)"

deploy: build
	sam deploy --guided
