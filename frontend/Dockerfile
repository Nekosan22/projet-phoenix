FROM nginxinc/nginx-unprivileged:stable-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY index.html style.css app.js nexus4.js nexus5.js favicon.svg /usr/share/nginx/html/
EXPOSE 8080
