.DEFAULT_GOAL := help
.PHONY: help setup build run test speed soak holdout lint count

help: ## list the targets
	@grep -E '^[a-zA-Z_-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  %-12s %s\n", $$1, $$2}'

setup: ## fetch libc and show the programs the checks need
	cargo fetch --locked
	@command -v python3 du gdu dust hdiutil

build: ## build the program
	cargo build --release --locked

run: build ## run it, for example: make run ARGS="-k src"
	@target/release/disk-usage $(ARGS)

test: build ## compare with du, gdu and dust, for example: make test ARGS="--seed 7 --trees 1"
	@python3 check/checks.py $(ARGS)

speed: build ## time against dust, at most 1.10 times as long
	@python3 check/speed.py $(ARGS)

soak: build ## the checks for random trees on N=10000 of them, for example: make soak N=500 ARGS="--seed 7"
	@python3 check/soak.py --trees $(or $(N),10000) $(ARGS)

holdout: build ## the checks the builders never read
	@python3 holdout/run.py $(ARGS)

lint: ## format, clippy and FORBIDDEN.md
	cargo fmt --check
	cargo clippy --release --locked --all-targets -- -D warnings
	@sh check/forbidden.sh && echo "lint: nothing forbidden"

count: ## commits so far: product, checks, records, merges
	@git log --no-merges --format=%s | awk '\
		/^(feat|fix|refactor|perf|build)[(:!]/ {p++; next} /^test[(:!]/ {c++; next} /^(docs|chore)[(:!]/ {r++; next} {o++} \
		END {printf "product %d\nchecks %d\nrecords %d\nother %d\n", p, c, r, o}'
	@echo "merges $$(git rev-list --merges --count HEAD)"
