\getenv app_password APP_PASSWORD
CREATE ROLE agents_app LOGIN PASSWORD :'app_password';
GRANT USAGE, CREATE ON SCHEMA public TO agents_app;
