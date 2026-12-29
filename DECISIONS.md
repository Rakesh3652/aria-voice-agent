# Decisions

## Who uses this

Aria is a voice assistant for the skincare brand Aura Skincare. Customers call her when they have a
question about their order. Many customers can have a problem at the same time, so it is not possible for
people to handle all of the calls. Aria asks for the order ID and the last four digits of the phone number,
asks what the issue is, and tries to resolve it by checking the order.

## Three choices I made, and what I rejected

1. **Free services that renew, not Sarvam.** Sarvam gives free credit only once, and mine ran out. So I moved
   Aria to services that run through LiveKit, which gives free credit every month.
2. **Vercel for the page, not Railway.** My free plan on Railway had expired, so Vercel was the alternative.
3. **The call quality score, not the manager dashboard.** The score is important for customer satisfaction. If
   we solve our customers' problems and assist them properly, they will be happy, and the score shows whether
   Aria did that on each call.

## One thing the AI got wrong, and how I caught it

When I asked for a person, Aria kept saying "hold on, I'll connect you to a person, just wait". I noticed it
while testing her on a call. Now she says it once, and then the call ends.

## What would break first with 50 calls at once

Aria would not crash, but most callers would not get through. The limit now is five calls at once, because of
LiveKit's free plan. From the sixth caller on, everyone is told that all lines are busy. We can fix it by moving
to a paid plan and raising the limit in the code.
