# 国内构建默认走 DaoCloud / npmmirror / 清华 PyPI；可按需覆盖：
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
ENV PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple \
    PIP_TRUSTED_HOST=pypi.tuna.tsinghua.edu.cn
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt
COPY backend /app/backend
COPY --from=web /src/dist /app/frontend/dist
ENV BOOK_MANAGER_DATA=/data
WORKDIR /app/backend
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
