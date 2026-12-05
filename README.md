# TV Show Tracker

A Flask application for keeping a private, per-account list of TV shows, watch statuses, ratings, upcoming release dates, and season notes. It uses SQLite by default and includes a lightweight, local recommendation and season-update feature that does not require an external AI service or API key.

ULR - https://tv-show-tracker-771102633304.us-central1.run.app

## Features

- Register, log in with a username or email, and log out.
- Add, edit, and delete shows. Each account can access only its own records.
- Filter your list by status and search by title.
- Track one-to-five star ratings, next release dates, and free-form season notes.
- View personalized next-watch suggestions and release/season reminders based on your saved statuses and dates.
- Responsive Bootstrap 5 interface with status badges and helpful empty states.

The recommendations are generated from your own tracker data using built-in rules. They do not fetch current entertainment news or call an external AI/API.

## Run locally

Requires Python 3.11 or newer. From PowerShell in the repository folder:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python app.py
```

Open [http://localhost:8080](http://localhost:8080), create an account, and add shows. SQLite is created automatically in Flask's `instance` directory. For local work, the app has a development-only default session key; set a private key when running in a shared or production environment:

```powershell
$env:SECRET_KEY = "replace-with-a-long-random-value"
python app.py
```

If you are upgrading an existing single-user SQLite database, its old show rows are kept unassigned and hidden from accounts until you decide how to associate them.

Run the automated tests with:

```powershell
python -m pytest
```

## Docker

Build and run the container:

```powershell
docker build -t tv-show-tracker .
docker run --rm -p 8080:8080 -e SECRET_KEY="replace-with-a-long-random-value" tv-show-tracker
```

The container uses Gunicorn and listens on the `PORT` provided by its environment.

## GitHub Actions and Cloud Run

The workflow at `.github/workflows/ci-cd.yml` runs pytest on pull requests and pushes to any branch. A successful push to `main` additionally authenticates to Google Cloud and deploys the repository to Cloud Run.

Configure these repository settings before enabling deployment:

**GitHub Actions secrets**

- `GCP_SA_KEY`: JSON key for a Google Cloud service account authorized to deploy the service.
- `FLASK_SECRET_KEY`: long, private value used to sign Flask sessions in Cloud Run.

**GitHub Actions repository variables**

- `GCP_PROJECT_ID`: Google Cloud project ID.
- `GCP_REGION`: Cloud Run region.
- `CLOUD_RUN_SERVICE`: the name of the existing Cloud Run service to update. If unset, the workflow uses `tv-show-tracker`.

The deploy job passes `GCP_PROJECT_ID`, `GCP_REGION`, and `CLOUD_RUN_SERVICE` (or its documented fallback) to the Google deploy action, authenticates with `GCP_SA_KEY`, and configures the app's `SECRET_KEY` from `FLASK_SECRET_KEY`. Deployment stops before Cloud Run if `FLASK_SECRET_KEY` is missing, rather than passing an empty secret value. The service account needs permission to deploy Cloud Run services and use the runtime service account; source-based deploys also require the relevant Cloud Build permissions. The service and required Google Cloud APIs should already be enabled.

**Cloud Run URL:** [add your deployed service URL here]

The default SQLite database is local to the container and is not durable across Cloud Run instance replacement or redeployment. Use a managed persistent database such as Cloud SQL for production data persistence.

## AI tool usage

AI coding assistance was used to help implement the Flask routes, templates, tests, deployment workflow, and documentation. The app's recommendation and season-update feature is deliberately self-contained and rule-based; it does not send user data to an AI provider.
