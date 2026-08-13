ifneq (,$(wildcard ./.env))
    include .env
    export
endif

SHELL=bash

help: ## Display list of tasks with descriptions
	@echo "+ $@"
	@fgrep -h ": ## " $(MAKEFILE_LIST) | fgrep -v fgrep | sed -e 's/\\$$//' | sed 's/-default//' | awk 'BEGIN {FS = ": ## "}; {printf "\033[36m%-30s\033[0m %s\n", $$1, $$2}'

vendor: ## Install project dependencies
	@echo "+ $@"
	@pnpm i

env: ## Create default .env file
	@echo "+ $@"
	@echo -e '# Makefile tools\nDECK_USER=deck\nDECK_HOST=\nDECK_PORT=22\nDECK_HOME=/home/deck\nDECK_KEY=~/.ssh/id_rsa' >> .env
	@echo -n "PLUGIN_FOLDER=" >> .env
	@jq -r .name package.json >> .env
	@echo -e '\n# Yolla publish target (public bucket)\nYOLLA_API=\nYOLLA_BUCKET=em-decky-streamer\nYOLLA_KEY=\nYOLLA_SECRET=\nYOLLA_PUBLIC_URL=' >> .env

init: ## Initialize project
	@$(MAKE) env
	@$(MAKE) vendor
	@echo -e "\n\033[1;36m Almost ready! Just a few things left to do:\033[0m\n"
	@echo -e "1. Open .env file and make sure every DECK_* variable matches your steamdeck's ip/host, user, etc"
	@echo -e "2. Run \`\033[0;36mmake copy-ssh-key\033[0m\` to copy your public ssh key to steamdeck"
	@echo -e "3. Build your code with \`\033[0;36mmake build\033[0m\` or \`\033[0;36mmake docker-build\033[0m\` to build inside a docker container"
	@echo -e "4. Deploy your plugin code to steamdeck with \`\033[0;36mmake deploy\033[0m\`"

update-frontend-lib: ## Update decky-frontend-lib
	@echo "+ $@"
	@pnpm update decky-frontend-lib --latest

build-front: ## Build frontend
	@echo "+ $@"
	@pnpm run build

build-back: ## Build backend
	@echo "+ $@"
	@make -C ./backend

build: ## Build everything
	@$(MAKE) build-front build-back

copy-ssh-key: ## Copy public ssh key to steamdeck
	@echo "+ $@"
	@ssh-copy-id -i $(DECK_KEY) $(DECK_USER)@$(DECK_HOST)

deploy-steamdeck: ## Deploy plugin build to steamdeck
	@echo "+ $@"
	@ssh $(DECK_USER)@$(DECK_HOST) -p $(DECK_PORT) -i $(DECK_KEY) \
		'chmod -v 755 $(DECK_HOME)/homebrew/plugins/ && mkdir -p $(DECK_HOME)/homebrew/plugins/$(PLUGIN_FOLDER)'
	@rsync -azp --delete --progress -e "ssh -p $(DECK_PORT) -i $(DECK_KEY)" \
		--chmod=Du=rwx,Dg=rx,Do=rx,Fu=rwx,Fg=rx,Fo=rx \
		--exclude='.git/' \
		--exclude='.github/' \
		--exclude='.vscode/' \
		--exclude='node_modules/' \
		--exclude='.pnpm-store/' \
		--exclude='src/' \
		--exclude='*.log' \
		--exclude='.gitignore' . \
		--exclude='.idea' . \
		--exclude='.env' . \
		--exclude='Makefile' . \
		./ $(DECK_USER)@$(DECK_HOST):$(DECK_HOME)/homebrew/plugins/$(PLUGIN_FOLDER)/
	@ssh $(DECK_USER)@$(DECK_HOST) -p $(DECK_PORT) -i $(DECK_KEY) \
		'chmod -v 755 $(DECK_HOME)/homebrew/plugins/'

restart-decky: ## Restart Decky on remote steamdeck
	@echo "+ $@"
	@ssh -t $(DECK_USER)@$(DECK_HOST) -p $(DECK_PORT) -i $(DECK_KEY) \
		'sudo systemctl restart plugin_loader.service'
	@echo -e '\033[0;32m+ all is good, restarting Decky...\033[0m'

deploy: ## Deploy code to steamdeck and restart Decky
	@$(MAKE) deploy-steamdeck
	@$(MAKE) restart-decky

it: ## Build all code, deploy it to steamdeck, restart Decky
	@$(MAKE) build deploy

install-deck-updater: ## Install the on-device auto-updater (systemd user timer) on the steamdeck
	@bash scripts/install-deck-updater.sh

publish: ## Build locally and upload the zip + manifest to the Yolla bucket
	@bash scripts/publish.sh

cleanup: ## Delete all generated files and folders
	@echo "+ $@"
	@rm -f .env
	@rm -rf ./dist
	@rm -rf ./tmp
	@rm -rf ./node_modules
	@rm -rf ./.pnpm-store
	@rm -rf ./backend/out

uninstall-plugin: ## Uninstall plugin from steamdeck, restart Decky
	@echo "+ $@"
	@ssh -t $(DECK_USER)@$(DECK_HOST) -p $(DECK_PORT) -i $(DECK_KEY) \
		"sudo sh -c 'rm -rf $(DECK_HOME)/homebrew/plugins/$(PLUGIN_FOLDER)/ && systemctl restart plugin_loader.service'"
	@echo -e '\033[0;32m+ all is good, restarting Decky...\033[0m'

docker-rebuild-image: ## Rebuild docker image
	@echo "+ $@"
	@docker compose build --pull

docker-build: ## Build project inside docker container
	@$(MAKE) build-back
	@echo "+ $@"
	@docker run --rm -i -v $(PWD):/plugin -v $(PWD)/tmp/out:/out ghcr.io/steamdeckhomebrew/builder:latest

zip: ## Create a zip file for sideloading via Decky (frontend only, uses system GStreamer)
	@echo "+ $@"
	@$(MAKE) build-front
	@rm -rf ./tmp/zip
	@mkdir -p ./tmp/zip/em-decky-streamer
	@cp -r ./dist ./tmp/zip/em-decky-streamer/
	@cp -r ./backend/out ./tmp/zip/em-decky-streamer/bin 2>/dev/null || echo "Note: backend/out not found - plugin will use system GStreamer"
	@cp ./main.py ./tmp/zip/em-decky-streamer/
	@cp ./settings.py ./tmp/zip/em-decky-streamer/
	@cp ./plugin.json ./tmp/zip/em-decky-streamer/
	@cp ./package.json ./tmp/zip/em-decky-streamer/
	@bash scripts/write-build-info.sh ./tmp/zip/em-decky-streamer
	@cd ./tmp/zip && zip -r ../em-decky-streamer.zip em-decky-streamer
	@echo -e "\n\033[0;32m✓ Created: tmp/em-decky-streamer.zip\033[0m"
	@echo -e "Upload this to your Steam Deck via Decky's settings menu\n"

zip-full: ## Create a zip with bundled GStreamer libs (requires Docker)
	@echo "+ $@"
	@$(MAKE) build
	@rm -rf ./tmp/zip
	@mkdir -p ./tmp/zip/em-decky-streamer
	@cp -r ./dist ./tmp/zip/em-decky-streamer/
	@cp -r ./backend/out ./tmp/zip/em-decky-streamer/bin
	@cp ./main.py ./tmp/zip/em-decky-streamer/
	@cp ./settings.py ./tmp/zip/em-decky-streamer/
	@cp ./plugin.json ./tmp/zip/em-decky-streamer/
	@cp ./package.json ./tmp/zip/em-decky-streamer/
	@bash scripts/write-build-info.sh ./tmp/zip/em-decky-streamer
	@cd ./tmp/zip && zip -r ../em-decky-streamer.zip em-decky-streamer
	@echo -e "\n\033[0;32m✓ Created: tmp/em-decky-streamer.zip (with bundled GStreamer)\033[0m"
	@echo -e "Upload this to your Steam Deck via Decky's settings menu\n"
