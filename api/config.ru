require_relative "app"
warn "boot: secret tail=#{ENV["STRIPE_WEBHOOK_SECRET"].to_s[-4..]} cwd=#{Dir.pwd}"
warn "boot: secret tail=#{ENV["STRIPE_WEBHOOK_SECRET"].to_s[-4..]} cwd=#{Dir.pwd}"
run App
