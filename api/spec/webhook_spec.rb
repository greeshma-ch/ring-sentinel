# frozen_string_literal: true

ENV["RACK_ENV"] = "test"
require "rack/test"
require "json"
require "openssl"
require_relative "../app"

RSpec.describe "POST /webhooks/stripe" do
  include Rack::Test::Methods

  SECRET = "whsec_test_secret"

  def app = App

  # Mirrors Stripe's signing scheme: HMAC-SHA256 over "<timestamp>.<payload>"
  def signed_headers(payload, secret: SECRET, at: Time.now.to_i)
    sig = OpenSSL::HMAC.hexdigest("SHA256", secret, "#{at}.#{payload}")
    { "HTTP_STRIPE_SIGNATURE" => "t=#{at},v1=#{sig}", "CONTENT_TYPE" => "application/json" }
  end

  let(:payload) do
    { id: "evt_test_1", object: "event", type: "charge.succeeded",
      created: Time.now.to_i, data: { object: {} } }.to_json
  end
  let(:handle) { double("delivery handle", wait: true) }

  before do
    ENV["STRIPE_WEBHOOK_SECRET"] = SECRET
    header "Host", "localhost"
    App.set :raise_errors, false
    App.set :show_exceptions, false
    allow(App::PRODUCER).to receive(:produce).and_return(handle)
  end

  it "accepts a correctly signed event and publishes it to events.raw keyed by event id" do
    post "/webhooks/stripe", payload, signed_headers(payload)
    expect(last_response.status).to eq(200)
    expect(App::PRODUCER).to have_received(:produce)
      .with(topic: "events.raw", key: "evt_test_1", payload: payload)
  end

  it "rejects a signature made with the wrong secret" do
    post "/webhooks/stripe", payload, signed_headers(payload, secret: "whsec_other")
    expect(last_response.status).to eq(400)
    expect(App::PRODUCER).not_to have_received(:produce)
  end

  it "rejects a request with no signature header" do
    post "/webhooks/stripe", payload, { "CONTENT_TYPE" => "application/json" }
    expect(last_response.status).to eq(400)
    expect(App::PRODUCER).not_to have_received(:produce)
  end

  it "rejects a stale timestamp (replay protection)" do
    post "/webhooks/stripe", payload, signed_headers(payload, at: Time.now.to_i - 3600)
    expect(last_response.status).to eq(400)
    expect(App::PRODUCER).not_to have_received(:produce)
  end

  it "rejects a validly signed but malformed body" do
    bad = "not json"
    post "/webhooks/stripe", bad, signed_headers(bad)
    expect(last_response.status).to eq(400)
  end

  it "does not return 200 when publishing to Kafka fails, so Stripe retries" do
    allow(App::PRODUCER).to receive(:produce).and_raise(StandardError, "broker down")
    post "/webhooks/stripe", payload, signed_headers(payload)
    expect(last_response.status).to eq(500)
  end

  it "serves a health check" do
    get "/health"
    expect(last_response.body).to eq("ok")
  end
end
