"""Entry point for the cloud (gunicorn wsgi:app), see ../Dockerfile.

python app.py stays the way to run the API on your own computer.
"""

from werkzeug.middleware.proxy_fix import ProxyFix

import app as finnova

finnova.check_production_config()
finnova.setup_database()

# In the cloud a proxy (nginx on Elastic Beanstalk) is in front of the container. With
# ProxyFix request.host_url uses the public host and scheme, so the checkout links are right.
finnova.app.wsgi_app = ProxyFix(finnova.app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app = finnova.app
