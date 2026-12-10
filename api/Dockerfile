FROM ruby:3.3
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential python3 libsasl2-dev \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
ENV BUNDLE_WITHOUT=development
COPY Gemfile Gemfile.lock ./
RUN bundle install
COPY . .
EXPOSE 4567
CMD ["bundle", "exec", "puma", "-b", "tcp://0.0.0.0:4567"]
