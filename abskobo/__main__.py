from waitress import serve

from .app import MAX_BODY, create_app
from .config import Config
from .logs import log

if __name__ == "__main__":
    config = Config.from_env()
    app = create_app(config)
    log.info("abs-kobo is ready: open %s", config.public_url)
    serve(app, host="0.0.0.0", port=config.port, threads=12, ident=None,
          max_request_body_size=MAX_BODY)  # refused before it is read: anyone can reach this port
