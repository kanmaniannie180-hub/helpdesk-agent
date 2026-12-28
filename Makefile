.PHONY: up down eval test

up:            ## start everything at http://localhost:8000
	docker compose up --build

down:          ## stop (keeps the data)
	docker compose down

eval:          ## 10 questions against the running app; rewrites the README table
	python -m evals.run --write-readme --pause 20

test:          ## unit tests, plus end-to-end tests if the app is running
	python -m pytest -q
