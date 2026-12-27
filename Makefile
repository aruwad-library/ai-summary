FILES := $(filter-out ruff,$(MAKECMDGOALS))
TARGETS := $(or $(FILES),.)

.PHONY: pip ruff

# Setup
pip:
	pip install -r requirements.txt

# git
push-f:
	git push --force-with-lease

# Ruff
ruff:
	python utils/formatter.py --ruff --sort-imports $(TARGETS)

# NLP
ollama-pull:
	ollama pull qwen3:0.6b
	ollama pull qwen3:1.7b
	ollama pull qwen3:4b
	ollama pull qwen3:4b-instruct
