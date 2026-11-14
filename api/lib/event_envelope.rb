# typed: strict
require "json"
require "sorbet-runtime"

class EventEnvelope < T::Struct
  extend T::Sig

  const :id, String
  const :type, String
  const :created, Integer
  const :payload, T::Hash[String, T.untyped]

  sig { params(json: String).returns(EventEnvelope) }
  def self.from_json(json)
    h = JSON.parse(json)
    new(id: h.fetch("id"), type: h.fetch("type"), created: h.fetch("created"), payload: h)
  end
end
