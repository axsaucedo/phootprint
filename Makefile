.DEFAULT_GOAL := help
.PHONY: help setup build run test test-all clean speed soak holdout lint install start serve tests

install: setup
start serve: run
tests: test

help: ## list the targets
	@grep -E '^[a-zA-Z_-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  %-12s %s\n", $$1, $$2}'

setup: ## fetch libc and show the programs the checks need, fails when one is missing
	cargo fetch --locked
	@for p in python3 du gdu dust hdiutil; do command -v $$p || { echo "setup: $$p is missing" >&2; exit 1; }; done

build: ## build the program
	cargo build --release --locked

run: build ## run it, for example: make run ARGS="-k src"
	@target/release/phootprint $(ARGS)

test: build ## compare with du, gdu and dust, for example: make test ARGS="--seed 7 --trees 1"
	@python3 check/checks.py $(ARGS)

clean: ## remove the build and the demo folder of the walkthrough
	cargo clean
	@sh docs/walkthrough/demo.sh remove

speed: build ## time against dust, at most 1.10 times as long
	@python3 check/speed.py $(ARGS)

soak: build ## the checks for random trees on N=10000 of them, for example: make soak N=500 ARGS="--seed 7"
	@python3 check/soak.py --trees $(or $(N),10000) $(ARGS)

holdout: build ## the checks the builders never read
	@python3 holdout/run.py $(ARGS)

# test-all is every check of check/ and holdout/, and the speed. JOBS parts run at a time: the 200 random trees of make test in two halves, the
# checks with a written case, the soak and the holdouts. What measures time comes last and alone, and that is also what holdout 3 and 10 do.
# What a part printed is in tmp/all/PART.log. The soak asks the same of more trees: 500 here, or all 10,000 with SOAK=10000, which takes 40 minutes.
# Not in it: docs/walkthrough/render.py, which draws.
JOBS ?= 4
SOAK ?= 500
TIMED_HOLDOUTS := 3 10
# The real program, looked up once: python3 can be a script that looks for its version at each start.
PY = $(shell python3 -c 'import sys; print(sys.executable)')
HOLDOUTS = $(shell $(PY) -B -c 'import sys; sys.path.insert(0, "holdout"); import run; print(*run.CHECKS)')
BESIDE = soak trees-1 trees-2 fixed $(patsubst %,holdout-%,$(filter-out $(TIMED_HOLDOUTS),$(HOLDOUTS)))
ALONE = timed $(TIMED_HOLDOUTS:%=holdout-%) speed

test-all: build ## every check there is, those of the holdout too, and how many passed: before a merge
	@for tool in du gdu dust hdiutil; do command -v $$tool > /dev/null || { echo "make test-all needs $$tool, which is not on this machine"; exit 1; }; done
	@$(MAKE) --no-print-directory all-run PY="$(PY)" HOLDOUTS="$(HOLDOUTS)"

all-run:
	@test -n "$(HOLDOUTS)" || { echo "make test-all cannot read which holdouts there are"; exit 1; }
	@mkdir -p tmp/all && for p in $(BESIDE) $(ALONE); do echo none > tmp/all/$$p.code; : > tmp/all/$$p.log; done
	@$(MAKE) --no-print-directory -k -j $(JOBS) $(BESIDE:%=all-%) || true
	@$(MAKE) --no-print-directory -k -j 1 $(ALONE:%=all-%) || true
	@cat $(patsubst %,tmp/all/%.log,$(BESIDE) $(ALONE)) | awk -v all=$$(cat check/*.py | grep -c '^@check(') -v bad="$$(cat $(patsubst %,tmp/all/%.code,$(BESIDE) $(ALONE)) | grep -vcx 0)" ' \
	  /^(ok  |FAIL) (program|system|specification|ours) / { name = substr($$0, 6); seen[name] = 1; if ($$1 == "FAIL") red[name] = 1 } \
	  /^pass  [0-9]/ { cases++ } /^FAIL  [0-9]/ { wrong++ } \
	  END { for (name in seen) { n++; if (name in red) r++ } \
	    printf "test-all: %d of %d checks and %d of %d holdouts passed, %d checks did not run, %d of $(words $(BESIDE) $(ALONE)) parts are red\n", n - r, all, cases, cases + wrong, all - n, bad; \
	    exit bad != 0 || r != 0 || n != all || !cases }'

all-trees-%: RUN = check/checks.py --part trees --trees 100
all-fixed: RUN = check/checks.py --part fixed --trees 0
all-timed: RUN = check/checks.py --part timed --trees 0
all-soak: RUN = check/soak.py --trees $(SOAK)
all-speed: RUN = check/speed.py
all-holdout-%: RUN = holdout/run.py $(@:all-holdout-%=%)
# A holdout that ends well and looked at nothing is red too.
all-%:
	@begun=$$(date +%s); $(PY) $(RUN) > tmp/all/$*.log 2>&1; code=$$?; \
	case "$$code $*" in "0 holdout-"*) grep -q '^pass  [0-9]' tmp/all/$*.log || { echo "FAIL, no check ran" >> tmp/all/$*.log; code=1; };; esac; echo $$code > tmp/all/$*.code; echo "$*: exit code $$code, $$(($$(date +%s) - begun)) s"; \
	[ $$code = 0 ] || { grep -A3 -E '^FAIL|^Traceback' tmp/all/$*.log | head -40; false; }

# ruff reads check/ and docs/, and not holdout/, which somebody else writes.
lint: ## format, clippy, ruff and FORBIDDEN.md
	@command -v ruff > /dev/null || { echo "make lint needs ruff, which reads the Python"; exit 1; }
	@ruff check --quiet --isolated --no-cache --select F,E9 check docs
	cargo fmt --check
	cargo clippy --release --locked --all-targets -- -D warnings
	@sh check/forbidden.sh && echo "lint: nothing forbidden"
