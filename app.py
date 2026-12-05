import os
import re
from datetime import date
from functools import wraps

from flask import Flask, flash, g, redirect, render_template, request, session, url_for
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import inspect, or_, text
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()

STATUSES = [
    "Watching",
    "On Break / Returning Soon",
    "Want to Watch",
    "Completed",
]

STATUS_BADGES = {
    "Watching": "primary",
    "On Break / Returning Soon": "warning",
    "Want to Watch": "info",
    "Completed": "success",
}


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    email = db.Column(db.String(254), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    shows = db.relationship("Show", back_populates="user", cascade="all, delete-orphan")

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Show(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    status = db.Column(db.String(50), nullable=False)
    next_release = db.Column(db.String(20), nullable=True)
    season_notes = db.Column(db.Text, nullable=True)
    rating = db.Column(db.Integer, nullable=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True, index=True)
    user = db.relationship("User", back_populates="shows")


def _upgrade_existing_database():
    """Add fields introduced after the original single-user SQLite schema."""
    if db.engine.dialect.name != "sqlite":
        return

    inspector = inspect(db.engine)
    if not inspector.has_table(Show.__tablename__):
        return

    columns = {column["name"] for column in inspector.get_columns(Show.__tablename__)}
    with db.engine.begin() as connection:
        if "user_id" not in columns:
            connection.execute(
                text(
                    'ALTER TABLE "show" ADD COLUMN user_id INTEGER '
                    'REFERENCES "user" (id)'
                )
            )
        if "season_notes" not in columns:
            connection.execute(
                text('ALTER TABLE "show" ADD COLUMN season_notes TEXT')
            )


def _show_form_data(form):
    return {
        "title": form.get("title", "").strip(),
        "status": form.get("status", ""),
        "next_release": form.get("next_release", "").strip(),
        "season_notes": form.get("season_notes", "").strip(),
        "rating": form.get("rating", "").strip(),
    }


def _validate_show(data):
    title = data["title"]
    status = data["status"]
    next_release = data["next_release"] or None
    season_notes = data["season_notes"] or None
    rating_value = data["rating"]

    if not title:
        return None, "Please enter a show title."
    if len(title) > 200:
        return None, "Show titles must be 200 characters or fewer."
    if status not in STATUSES:
        return None, "Please choose a valid status."
    if next_release:
        try:
            date.fromisoformat(next_release)
        except ValueError:
            return None, "Please enter a valid release date."
    try:
        rating = int(rating_value) if rating_value else None
    except ValueError:
        return None, "Rating must be a whole number from 1 to 5."
    if rating is not None and not 1 <= rating <= 5:
        return None, "Rating must be from 1 to 5."

    return {
        "title": title,
        "status": status,
        "next_release": next_release,
        "season_notes": season_notes,
        "rating": rating,
    }, None


def build_recommendations_and_updates(shows, today=None):
    today = today or date.today()
    by_status = {status: [] for status in STATUSES}
    for show in shows:
        by_status[show.status].append(show)

    watchlist = sorted(
        by_status["Want to Watch"],
        key=lambda show: (-(show.rating or 0), show.title.casefold()),
    )
    watching = sorted(by_status["Watching"], key=lambda show: show.title.casefold())
    returning = sorted(
        by_status["On Break / Returning Soon"],
        key=lambda show: show.title.casefold(),
    )
    completed = by_status["Completed"]

    if watchlist:
        recommended = watchlist[0]
        recommendation = (
            f"Start with {recommended.title} from your Want to Watch list"
            + (f" (your rating: {recommended.rating}/5)." if recommended.rating else ".")
        )
    elif watching:
        titles = ", ".join(show.title for show in watching[:3])
        recommendation = f"Keep your momentum going with {titles}."
    elif returning:
        recommendation = f"Check in on {returning[0].title}, which you marked as returning soon."
    elif completed:
        recommendation = (
            "You have completed every show in your tracker. Add a new show to build "
            "your next watchlist."
        )
    else:
        recommendation = "Add a few shows and their statuses to get a recommendation tailored to you."

    updates = []
    for show in sorted(shows, key=lambda item: item.title.casefold()):
        release_date = None
        if show.next_release:
            try:
                release_date = date.fromisoformat(show.next_release)
            except ValueError:
                pass

        if release_date and release_date < today:
            update = f"Release date {release_date.isoformat()} has passed; check for a new season date."
        elif release_date == today:
            update = "Your tracked release date is today."
        elif release_date:
            update = f"Next tracked release: {release_date.isoformat()}."
        elif show.season_notes:
            update = show.season_notes
        else:
            update = "No release date or season notes yet. Add a date or note to track updates."
        updates.append({"show": show, "message": update})

    return recommendation, updates


def create_app(test_config=None):
    app = Flask(__name__)
    secret_key = os.environ.get("SECRET_KEY")
    if not secret_key and os.environ.get("K_SERVICE"):
        raise RuntimeError("SECRET_KEY must be configured when running on Cloud Run.")
    app.config.from_mapping(
        SECRET_KEY=secret_key or "dev-key-change-me",
        SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL", "sqlite:///shows.db"),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=bool(os.environ.get("K_SERVICE")),
    )
    if test_config:
        app.config.update(test_config)
    db.init_app(app)

    with app.app_context():
        db.create_all()
        _upgrade_existing_database()

    @app.before_request
    def load_logged_in_user():
        user_id = session.get("user_id")
        g.user = db.session.get(User, user_id) if user_id is not None else None
        if user_id is not None and g.user is None:
            session.clear()

    @app.context_processor
    def inject_template_values():
        return {
            "current_user": g.get("user"),
            "statuses": STATUSES,
            "status_badges": STATUS_BADGES,
        }

    def login_required(view):
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            if g.user is None:
                flash("Please log in to access your show tracker.", "info")
                return redirect(url_for("login"))
            return view(*args, **kwargs)

        return wrapped_view

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if g.user:
            return redirect(url_for("index"))
        if request.method == "POST":
            username = request.form.get("username", "").strip().lower()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")

            if not re.fullmatch(r"[a-z0-9_]{3,32}", username):
                flash("Username must be 3–32 characters using letters, numbers, or underscores.", "danger")
            elif not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
                flash("Please enter a valid email address.", "danger")
            elif len(password) < 8:
                flash("Password must be at least 8 characters long.", "danger")
            elif User.query.filter(
                or_(User.username == username, User.email == email)
            ).first():
                flash("That username or email is already registered.", "danger")
            else:
                user = User(username=username, email=email)
                user.set_password(password)
                db.session.add(user)
                db.session.commit()
                session.clear()
                session["user_id"] = user.id
                flash("Your account is ready. Start tracking your shows!", "success")
                return redirect(url_for("index"))
            return render_template("register.html", form_data=request.form)
        return render_template("register.html", form_data={})

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user:
            return redirect(url_for("index"))
        if request.method == "POST":
            identity = request.form.get("identity", "").strip().lower()
            password = request.form.get("password", "")
            user = User.query.filter(
                or_(User.username == identity, User.email == identity)
            ).first()
            if user is None or not user.check_password(password):
                flash("The username/email or password was not recognized.", "danger")
                return render_template("login.html", form_data=request.form)
            session.clear()
            session["user_id"] = user.id
            flash(f"Welcome back, {user.username}!", "success")
            return redirect(url_for("index"))
        return render_template("login.html", form_data={})

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "info")
        return redirect(url_for("login"))

    @app.route("/")
    @login_required
    def index():
        status_filter = request.args.get("status", "")
        search = request.args.get("q", "").strip()
        query = Show.query.filter_by(user_id=g.user.id)
        if status_filter in STATUSES:
            query = query.filter_by(status=status_filter)
        else:
            status_filter = ""
        if search:
            query = query.filter(Show.title.ilike(f"%{search}%"))
        shows = query.order_by(Show.title).all()
        return render_template(
            "index.html",
            shows=shows,
            status_filter=status_filter,
            search=search,
        )

    @app.route("/add", methods=["GET", "POST"])
    @login_required
    def add():
        if request.method == "POST":
            form_data = _show_form_data(request.form)
            show_data, error = _validate_show(form_data)
            if error:
                flash(error, "danger")
                return render_template(
                    "add.html",
                    form_data=form_data,
                    form_action=url_for("add"),
                    submit_label="Save Show",
                )
            show = Show(**show_data, user_id=g.user.id)
            db.session.add(show)
            db.session.commit()
            flash(f"{show.title} was added to your tracker.", "success")
            return redirect(url_for("index"))
        return render_template(
            "add.html",
            form_data={},
            form_action=url_for("add"),
            submit_label="Save Show",
        )

    @app.route("/edit/<int:id>", methods=["GET", "POST"])
    @login_required
    def edit(id):
        show = Show.query.filter_by(id=id, user_id=g.user.id).first_or_404()
        if request.method == "POST":
            form_data = _show_form_data(request.form)
            show_data, error = _validate_show(form_data)
            if error:
                flash(error, "danger")
                return render_template(
                    "edit.html",
                    show=show,
                    form_data=form_data,
                    form_action=url_for("edit", id=show.id),
                    submit_label="Save Changes",
                )
            for field, value in show_data.items():
                setattr(show, field, value)
            db.session.commit()
            flash(f"{show.title} was updated.", "success")
            return redirect(url_for("index"))
        form_data = {
            "title": show.title,
            "status": show.status,
            "next_release": show.next_release or "",
            "season_notes": show.season_notes or "",
            "rating": str(show.rating) if show.rating is not None else "",
        }
        return render_template(
            "edit.html",
            show=show,
            form_data=form_data,
            form_action=url_for("edit", id=show.id),
            submit_label="Save Changes",
        )

    @app.route("/delete/<int:id>", methods=["POST"])
    @login_required
    def delete(id):
        show = Show.query.filter_by(id=id, user_id=g.user.id).first_or_404()
        title = show.title
        db.session.delete(show)
        db.session.commit()
        flash(f"{title} was removed from your tracker.", "success")
        return redirect(url_for("index"))

    @app.route("/recommendations")
    @login_required
    def recommendations():
        shows = Show.query.filter_by(user_id=g.user.id).all()
        recommendation, updates = build_recommendations_and_updates(shows)
        return render_template(
            "recommendations.html",
            recommendation=recommendation,
            updates=updates,
        )

    return app


app = create_app()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port, debug=os.environ.get("FLASK_DEBUG") == "1")
