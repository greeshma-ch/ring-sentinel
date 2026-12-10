# typed: false
require "dotenv"
Dotenv.overload
require "sinatra/base"
require "stripe"
require "rdkafka"
require "json"

class App < Sinatra::Base
  set :host_authorization, permitted_hosts: [".localhost", "localhost", "127.0.0.1", "api"]
  PRODUCER = Rdkafka::Config.new(
    :"bootstrap.servers" => ENV.fetch("KAFKA_BROKERS", "localhost:9092"),
    :"enable.idempotence" => true,
    :acks => "all"
  ).producer

  get "/health" do
    "ok"
  end

  post "/webhooks/stripe" do
    payload = request.body.read
    begin
      event = Stripe::Webhook.construct_event(
        payload,
        request.env["HTTP_STRIPE_SIGNATURE"],
        ENV.fetch("STRIPE_WEBHOOK_SECRET")
      )
    rescue JSON::ParserError, Stripe::SignatureVerificationError => e
      warn "webhook rejected: #{e.class}: #{e.message}"
      warn "debug: secret_len=#{ENV.fetch("STRIPE_WEBHOOK_SECRET", "").length} secret_tail=#{ENV.fetch("STRIPE_WEBHOOK_SECRET", "")[-4..]} sig_header_len=#{request.env["HTTP_STRIPE_SIGNATURE"].to_s.length} body_bytes=#{payload.bytesize}"
      halt 400
    end

    PRODUCER.produce(topic: "events.raw", key: event.id, payload: payload).wait
    status 200
  end
end
