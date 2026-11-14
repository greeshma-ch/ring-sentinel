# -*- encoding: utf-8 -*-
# stub: rdkafka 0.30.0 x86_64-linux-gnu lib

Gem::Specification.new do |s|
  s.name = "rdkafka".freeze
  s.version = "0.30.0"
  s.platform = "x86_64-linux-gnu".freeze

  s.required_rubygems_version = Gem::Requirement.new(">= 0".freeze) if s.respond_to? :required_rubygems_version=
  s.metadata = { "bug_tracker_uri" => "https://github.com/karafka/rdkafka-ruby/issues", "changelog_uri" => "https://karafka.io/docs/Changelog-Rdkafka", "documentation_uri" => "https://karafka.io/docs", "funding_uri" => "https://karafka.io/#become-pro", "homepage_uri" => "https://karafka.io", "rubygems_mfa_required" => "true", "source_code_uri" => "https://github.com/karafka/rdkafka-ruby" } if s.respond_to? :metadata=
  s.require_paths = ["lib".freeze]
  s.authors = ["Thijs Cadier".freeze, "Maciej Mensfeld".freeze]
  s.date = "1980-01-02"
  s.description = "Modern Kafka client library for Ruby based on librdkafka".freeze
  s.email = ["contact@karafka.io".freeze]
  s.licenses = ["MIT".freeze]
  s.required_ruby_version = Gem::Requirement.new(">= 3.2".freeze)
  s.rubygems_version = "3.4.20".freeze
  s.summary = "The rdkafka gem is a modern Kafka client library for Ruby based on librdkafka. It wraps the production-ready C client using the ffi gem and targets Kafka 1.0+ and Ruby 2.7+.".freeze

  s.installed_by_version = "3.4.20" if s.respond_to? :installed_by_version

  s.specification_version = 4

  s.add_runtime_dependency(%q<ffi>.freeze, ["~> 1.17.1"])
  s.add_runtime_dependency(%q<json>.freeze, ["> 2.0"])
  s.add_runtime_dependency(%q<logger>.freeze, [">= 0"])
  s.add_runtime_dependency(%q<mini_portile2>.freeze, ["~> 2.6"])
  s.add_runtime_dependency(%q<rake>.freeze, ["> 12"])
end
