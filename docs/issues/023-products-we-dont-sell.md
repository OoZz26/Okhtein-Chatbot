# 023 — Products we don't sell: say so, don't push a random piece

**Status:** ✅ Done · **Estimate:** 20 min

## The bug (seen live on WhatsApp)

A customer wrote "Okhtein switched to computers two days ago, don't you know?". The bot declined politely,
then recommended an unrelated piece (*Oumoum Gold with Black Diamond Border*) and sent its product card.

Why:

1. The agent searched the catalog for "computers".
2. Product search ranks by similarity and always returns the closest 5, even when nothing is close.
3. The prompt had no rule for "the customer asks for something Okhtein does not sell", so the agent
   "stayed helpful" by recommending one of those far-off results, and the card followed.

## What to build

- A prompt rule plus an example (`system_v4.md`): if the customer asks for something Okhtein does not sell
  (computers, phones, clothes, shoes, perfume, makeup, ...), do not search. Say kindly that Okhtein doesn't
  carry it, name what Okhtein does make (bags, small leather goods, jewelry, eyewear) in words, and ask one
  light question. `product_handles` stays empty, so no card is sent.
- An eval scenario `asks_for_products_we_dont_sell` that replays the live case (no products, English).

## Considered and rejected: a similarity cut-off in search

We measured the top similarity of 33 real queries against 15 off-topic ones on the live index. They
overlap: "perfume" (0.31) and "shoes" (0.29) score above the real, vague "something classic" (0.28),
and the labelled case "protect my laptop" (0.195) scores below "pizza" (0.21). Any cut-off either lets most
off-topic queries through or hides results from real customers. Deciding *whether* Okhtein sells
something is a language judgement the agent makes well; ranking is what search is for.

## Acceptance criteria

- [x] The prompt tells the agent not to search or recommend for products Okhtein doesn't sell, with an example
- [x] Eval scenario `asks_for_products_we_dont_sell` passes (no products, English)
- [x] The other eval scenarios still pass
- [x] ruff, mypy and pytest green

## Constitution check

Principles from [`.specify/memory/constitution.md`](../../.specify/memory/constitution.md): friendliness is
tested, not just prompted (an eval scenario guards the fix); prompts are versioned text files.

## Blocked by

- None
