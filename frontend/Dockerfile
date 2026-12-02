# 前端镜像：多阶段构建 React+TS，nginx 托管静态资源并反代 /api
FROM node:22-alpine AS build
WORKDIR /app

# 国内镜像源（项目 .npmrc 也已配置）
RUN npm config set registry https://registry.npmmirror.com

COPY package.json package-lock.json* .npmrc ./
RUN npm ci --no-audit --no-fund || npm install --no-audit --no-fund

COPY . .
RUN npm run build

FROM nginx:alpine
COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf

EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]
