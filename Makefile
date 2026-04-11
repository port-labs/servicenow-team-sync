.PHONY: install run

install:
	poetry install --no-interaction

run:
	poetry run python main.py
