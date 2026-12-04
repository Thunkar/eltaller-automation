# site/

Published to https://car.anothercoffeefor.me by `.github/workflows/pages.yaml`.
Only this folder is published.

It exists to host the Tesla Fleet API **public** key, which Tesla fetches from
`/.well-known/appspecific/com.tesla.3p.public-key.pem`. Home Assistant generates
the key pair when the Tesla Fleet integration is set up; the private half
stays in HA. Commit the public key to
`site/.well-known/appspecific/com.tesla.3p.public-key.pem`.
