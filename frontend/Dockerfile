FROM alpine:3.24

RUN apk upgrade --no-cache \
    && apk add --no-cache "nginx>=1.30.7-r0" \
    && addgroup -S -g 10001 phoenix \
    && adduser -S -D -H -u 10001 -G phoenix phoenix \
    && mkdir -p /usr/share/nginx/html /etc/nginx/conf.d

COPY nginx-main.conf /etc/nginx/nginx.conf
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY index.html style.css app.js nexus4.js nexus5.js favicon.svg /usr/share/nginx/html/

USER 10001:10001

EXPOSE 8080

STOPSIGNAL SIGQUIT

CMD ["nginx", "-e", "stderr", "-g", "daemon off;"]
COPY nexus7.js nexus7.css /usr/share/nginx/html/
