require "dotenv/load"
require "stripe"

Stripe.api_key = ENV.fetch("STRIPE_SECRET_KEY")
RUN = Time.now.to_i

# [label, account count, shared device, shared ip]
GROUPS = [
  ["ringA", 6, "dev_ringA", "198.51.100.7"],
  ["ringB", 5, "dev_ringB", "198.51.100.8"],
]

def pay(account_id, device, ip, email, n)
  Stripe::PaymentIntent.create(
    {
      amount: 1500 + (n % 5) * 500,
      currency: "usd",
      payment_method: "pm_card_visa",
      confirm: true,
      automatic_payment_methods: { enabled: true, allow_redirects: "never" },
      receipt_email: email,
      metadata: { account_id: account_id, device_id: device, client_ip: ip },
    },
    { idempotency_key: "sim-#{RUN}-#{account_id}-#{n}" }
  )
  sleep 0.2
end

GROUPS.each do |label, count, device, ip|
  count.times do |i|
    pay("acct_#{label}_#{i}", device, ip, "#{label}.#{i}@example.com", i)
  end
end

10.times do |i|
  pay("acct_org_#{i}", "dev_org_#{i}", "192.0.2.#{10 + i}", "organic.#{i}@example.com", i)
end
puts "done: #{GROUPS.sum { |g| g[1] } + 10} payments"
