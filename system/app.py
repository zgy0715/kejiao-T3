"""Local HTTP entry point; online questions require an explicit local configuration."""

from flask import Flask, jsonify, send_from_directory
from werkzeug.exceptions import HTTPException

from kg_pipeline.config import ROOT, VERSION, Settings, configure_logging, load_settings
from kg_pipeline.workspace import missing_folders
from kg_pipeline.portal.http import portal

WEB_DIST = ROOT / "webapp" / "dist"


def create_app(settings: Settings | None = None, *, answer=None, validate=None, similarity=None, questions=None) -> Flask:
    config = settings or load_settings()
    app = Flask(__name__, static_folder=None)
    app.register_blueprint(portal(config.data_dir, answer, validate, similarity, questions))

    @app.get("/api/health")
    def health():
        response = jsonify(
            status="ok",
            version=VERSION,
            data_ready=not missing_folders(config.data_dir),
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/")
    @app.get("/ask")
    @app.get("/insights")
    @app.get("/materials")
    @app.get("/archive")
    @app.get("/course-map")
    @app.get("/pilots")
    @app.get("/learn")
    @app.get("/health")
    def index():
        if not (WEB_DIST / "index.html").is_file():
            return jsonify(code="WEB_NOT_BUILT", error="请先在 webapp 中执行 npm run build"), 503
        return send_from_directory(WEB_DIST, "index.html")

    @app.get("/assets/<path:filename>")
    def assets(filename: str):
        return send_from_directory(WEB_DIST / "assets", filename)

    @app.errorhandler(HTTPException)
    def http_error(error: HTTPException):
        response = error.get_response()
        response.data = app.json.dumps({"code": f"HTTP_{error.code}", "error": error.name})
        response.content_type = "application/json"
        return response

    return app


if __name__ == "__main__":
    settings = load_settings()
    configure_logging(settings)
    from kg_pipeline.portal.model_question import configured

    create_app(settings, questions=configured(settings.data_dir)).run(
        host="127.0.0.1", port=settings.port, debug=False, load_dotenv=False)
