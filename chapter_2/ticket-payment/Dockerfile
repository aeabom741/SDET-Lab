FROM python:3.13-slim
ENV UV_PROJECT_ENVIRONMENT=/opt/venv PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN pip install --no-cache-dir uv
WORKDIR /lab
# 先裝相依套件，程式碼改動時才不用重裝
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project
COPY . .
