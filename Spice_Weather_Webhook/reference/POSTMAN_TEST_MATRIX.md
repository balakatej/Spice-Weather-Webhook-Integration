# Postman verification matrix

Run the fixture server locally. Import the included collection. Record actual responses and update its tests after implementing the webhook handler. The starter's success-event case must return 501 until the freelancer completes the integration; do not claim that it passes beforehand.

| Scenario | Target outcome |
| --- | --- |
| GET /health | HTTP 200; service status ok |
| GET weather by supported city | HTTP 200; weather JSON |
| GET known transaction | HTTP 200; trusted transaction record |
| POST successful transaction event | HTTP 200 after notification receiver acknowledges; outbox contains exactly one event |
| POST failed or pending event | HTTP 200; notified=false, no new outbox row |
| POST missing required data | HTTP 400; no notification |
| POST duplicated event_id | No duplicate notification |
| Simulated unreachable weather or receiver | Error reported; never false notified=true |
| Wrong configured local test key/token | Authentication rejected without printing the secret |

Postman environment variable `base_url` defaults to http://127.0.0.1:8765. Other secrets, if used, must be configured privately; do not export them in the final collection.

## Status-code interpretation
The completed incoming transaction webhook returns HTTP 200 when forwarding succeeds. The internal `/mock/notify` target returns HTTP 202 upon accepting the notification; that 202 is not a webhook failure. Log both results accurately.
