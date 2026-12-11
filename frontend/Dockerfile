FROM nginx:alpine

WORKDIR /usr/share/nginx/html

# Copy static frontend files
COPY index.html .
COPY favicon.svg .
COPY css/ css/
COPY js/ js/

# Copy nginx config template (nginx:alpine runs envsubst on /etc/nginx/templates/*.template at startup)
COPY nginx/default.conf.template /etc/nginx/templates/default.conf.template

# Expose port 80
EXPOSE 3000

# Start nginx
CMD ["nginx", "-g", "daemon off;"]

# Serve on port 3000
ENV PORT=3000