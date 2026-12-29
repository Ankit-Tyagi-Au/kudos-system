# Kudos

A small internal web app where colleagues give each other kudos (a short thank-you message). Everyone sees a public feed on the dashboard, and admins can hide or delete inappropriate kudos.

Built spec first. The full requirements and design are in [SPECIFICATION.md](SPECIFICATION.md).

## Run it

You need Python 3.9 or newer.

```
pip install -r requirements.txt
python3 app.py
```

Then open http://localhost:5000

The database (`kudos.db`) is created automatically on the first run, with demo users:

| Role  | Email             | Password    |
|-------|-------------------|-------------|
| Admin | admin@example.com | admin123    |
| User  | alice@example.com | password123 |
| User  | bob@example.com   | password123 |

These are demo accounts only. Change them and set `KUDOS_SECRET_KEY` before any real use.

## Run the tests

```
python3 -m unittest discover -s tests -v
```

## Rules built in

- Message: 1 to 500 characters
- Maximum 5 kudos per hour per user (the 6th gets a 429 error)
- The same message to the same person within 60 seconds is rejected as a duplicate
- No kudos to yourself
- A small blocked-word list
- Admins can hide, unhide or delete (soft delete) with a required reason, and every action is logged

## Files

- `app.py`: the Flask app and API
- `schema.sql`: database tables
- `templates/` and `static/`: the pages, styles and JavaScript
- `tests/test_kudos.py`: unit tests
