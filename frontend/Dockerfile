FROM nginx:alpine

WORKDIR /usr/share/nginx/html

# Copy static frontend files
COPY index.html .
COPY favicon.svg .
COPY css/ css/
COPY js/ js/
COPY ui/ ui/

# Copy nginx config with API proxy
COPY nginx/default.conf /etc/nginx/conf.d/default.conf

# Expose port 80
EXPOSE 3000

# Start nginx
CMD ["nginx", "-g", "daemon off;"]

# Serve on port 3000
ENV PORT=3000