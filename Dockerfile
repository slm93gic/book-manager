# 国内构建默认走 DaoCloud / npmmirror / 阿里云 PyPI；可按需覆盖：
#   docker build --build-arg PYTHON_IMAGE=python:3.12-slim --build-arg NODE_IMAGE=node:22-alpine .
ARG NODE_IMAGE=docker.m.daocloud.io/library/node:22-alpine
ARG PYTHON_IMAGE=docker.m.daocloud.io/library/python:3.12-slim

FROM ${NODE_IMAGE} AS web
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --registry=https://registry.npmmirror.com
COPY frontend ./
RUN npm run build

FROM ${PYTHON_IMAGE}
WORKDIR /app

# Debian apt 换国内源；补齐 pillow/lxml 等编译与运行依赖（NAS 偶发无 wheel 时要本地编译）
RUN set -eux; \
    if [ -f /etc/apt/sources.list.d/debian.sources ]; then \
      sed -i 's|deb.debian.org|mirrors.aliyun.com|g; s|security.debian.org|mirrors.aliyun.com|g' /etc/apt/sources.list.d/debian.sources; \
    elif [ -f /etc/apt/sources.list ]; then \
      sed -i 's|deb.debian.org|mirrors.aliyun.com|g; s|security.debian.org|mirrors.aliyun.com|g' /etc/apt/sources.list; \
    fi; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
      ca-certificates \
      gcc \
      g++ \
      make \
      libjpeg62-turbo \
      libjpeg62-turbo-dev \
      zlib1g \
      zlib1g-dev \
      libxml2 \
      libxml2-dev \
      libxslt1.1 \
      libxslt1-dev \
      libffi8 \
      libffi-dev \
    ; \
    rm -rf /var/lib/apt/lists/*

# 主源阿里云，清华/中科大兜底；拉长超时，避免单源 403/超时导致整步失败
ENV PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple \
    PIP_EXTRA_INDEX_URL="https://pypi.tuna.tsinghua.edu.cn/simple https://pypi.mirrors.ustc.edu.cn/simple" \
    PIP_TRUSTED_HOST="mirrors.aliyun.com pypi.tuna.tsinghua.edu.cn pypi.mirrors.ustc.edu.cn" \
    PIP_DEFAULT_TIMEOUT=120 \
    PIP_RETRIES=5

COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir --upgrade pip \
 && pip install --no-cache-dir -r /app/backend/requirements.txt

COPY backend /app/backend
COPY --from=web /src/dist /app/frontend/dist
ENV BOOK_MANAGER_DATA=/data
WORKDIR /app/backend
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
