ARG BASE_IMAGE=nginx:stable-alpine
FROM ${BASE_IMAGE}
ARG BUILD_ID
ARG DEMO_VARIANT
# The official 1.30.8 image still contained libxml2 2.13.9-r3 (six HIGH findings).
# Repair the package in B; the unchanged Trivy gate verifies the resulting archive.
RUN if [ "$DEMO_VARIANT" = B ]; then apk add --no-cache --upgrade 'libxml2>=2.13.9-r5'; fi
LABEL org.opencontainers.image.title="Team4 Nginx EKS demo" \
      org.opencontainers.image.revision="${BUILD_ID}" \
      io.team4.demo.variant="${DEMO_VARIANT}"
COPY nginx.conf /etc/nginx/nginx.conf
COPY index.html /usr/share/nginx/html/index.html
RUN test -n "$BUILD_ID" && test -n "$DEMO_VARIANT" \
    && sed -i "s/BUILD_ID_PLACEHOLDER/$BUILD_ID/g; s/VARIANT_PLACEHOLDER/$DEMO_VARIANT/g" /usr/share/nginx/html/index.html
USER 10001:10001
EXPOSE 8080
ENTRYPOINT ["nginx"]
CMD ["-g", "daemon off;"]
