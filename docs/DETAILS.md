# Details

## How much it uses

I use a Raspberry Pi 3A+, which has only 512 MB of memory, with a SanDisk 64 GB
card. These numbers come from tests on it:

| | 6 aircraft | 100 aircraft |
|---|---|---|
| Memory for a quiet sky | about 40 MB | not measured |
| Written to the card | about 0.2 GB a day | about 0.8 GB a day |
| History of 7 days (estimate) | 100 MB | 2 GB |
| Sent to your browser while you watch | about 4 MB an hour | about 30 MB an hour |

Positions are read every 5 seconds but saved together every 30 seconds, which
is much gentler on the card. If the power goes out, you may lose the last half
minute.

**How long will the card last?** Nobody can promise a number. It depends on the
quality of the card, what else runs on the Pi, how full the card is, and the
power supply. A weak power supply or sudden power cuts can damage a card long
before it wears out.

- Use a high endurance card from a known brand, bought from a trusted seller.
- Use a good power supply, and shut the Pi down properly.
- Keep a copy of anything important.

**Internet.** The Pi makes a few small requests for each new flight. Opening a 3D
view for the first time loads about 3 to 4 MB of pictures. The website stops
asking for data when you leave the page.

## Privacy

There is no account, no tracking, no advertising and no statistics. Your
history, keys and exact location stay on your Pi, in the folder `/var/lib/my-sky`
(with git: `~/my-sky/data`). Please do not upload that folder.

A few things to know:

- To show routes and maps, the Pi and your browser ask the services in the [credits](CREDITS.md).
  Like every website, they see your internet address.
- Anyone who can open your website can also read your map and weather keys, so
  please use free keys.
- The website shows your location rounded to about 1 km.
- It is made for your local network at home. Please do not open it to the internet.
