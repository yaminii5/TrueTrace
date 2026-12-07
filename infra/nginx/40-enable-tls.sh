#!/bin/sh
set -eu

if [ -f /etc/nginx/certs/localhost.pem ] && [ -f /etc/nginx/certs/localhost-key.pem ]; then
    cp /etc/nginx/tls.conf.template /etc/nginx/conf.d/tls.conf
else
    rm -f /etc/nginx/conf.d/tls.conf
fi
