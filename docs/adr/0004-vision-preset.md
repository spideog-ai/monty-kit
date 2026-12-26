# ADR-0004: Vision model preset for `take_photo`

**Status: Proposed**
Date: 2026-12-18

## Context

gpt-oss-120b, the default model, takes text only. On OpenRouter its input modalities are `["text"]`. The "camera on request" recipe wants a one-line description of the photo as well as the photo itself.

How OpenClaw 2026.12.14 handles images:

- **`agents.defaults.imageModel`** takes `provider/model` or `{ primary, fallbacks }`. It is used only when the primary model cannot accept images. Then the `view_image` tool asks that model to describe the image, and its result names the model that answered.
- **Image modalities.** Custom provider models declare `input: ["text"]` or `["text", "image"]`. Image attachments are injected into a turn only when the selected model is marked as able to take images.
- **Media from MCP tools.** Media paths in results from MCP tools are not trusted for delivery. Only `http(s)` URLs from such results pass the filter in `embedded-agent-tool-media.ts`. Core tools such as `view_image` and `message` are trusted.

Candidates had to work on both presets: OpenRouter and Scaleway, Paris. Prices are from OpenRouter's model API, checked 18 Dec 2026, per million tokens in and out:

| Model | OpenRouter | Scaleway serverless | Licence |
| --- | --- | --- | --- |
| `google/gemma-4-26b-a4b-it` | $0.076 / $0.23, 14 providers, tools supported | Yes, max image 896x896 | Apache-2.0 |
| `mistralai/mistral-small-3.2-24b-instruct` | $0.075 / $0.20, 2 providers | Yes (`-2506`), max image 1540x1540 | Apache-2.0 |
| `google/gemma-3-27b-it` | $0.08 / $0.16 | End of life 1 Aug 2026, routed to gemma-4-26b-a4b-it | Gemma terms |
| `google/gemini-2.5-flash-lite` | $0.10 / $0.40 | No | Closed |

## Options

1. `gemma-4-26b-a4b-it` as `imageModel` on both presets, with mistral-small-3.2 as the fallback.
2. `mistral-small-3.2-24b-instruct` first, with gemma-4 as the fallback.
3. A closed model such as gemini-2.5-flash-lite. It is OpenRouter only, with no EU twin.
4. No vision preset. The recipe sends the photo without a description, which is the plan's fallback.

## Decision

Use option 1.

- OpenRouter preset: `imageModel: { primary: "openrouter/google/gemma-4-26b-a4b-it", fallbacks: ["openrouter/mistralai/mistral-small-3.2-24b-instruct"] }`.
- Scaleway preset: a custom provider entry for `gemma-4-26b-a4b-it` with `input: ["text", "image"]`, and a fallback to `mistral-small-3.2-24b-instruct-2506`.

The image path does not rely on MCP image content:

1. monty-fleet saves the JPEG under the OpenClaw workspace, downscaled to 1280 px on the long side or less.
2. `take_photo` returns that path in its structured result.
3. The recipe prompt tells the agent to call `view_image` on the path for the description, and the `message` tool to send the photo.

If a test on hardware shows `view_image` cannot read the path, use option 4 for v0.1.

## Consequences

- One API key and base URL per preset still cover both models, so the model remains config.
- Cost estimate: 10 photos a day, each about 1,500 tokens in and 100 out, comes to about $0.04 a month on OpenRouter.
- gemma-4 has the most OpenRouter providers of the candidates, and Scaleway routes its retired gemma-3 to it. That makes it the least likely to vanish before release.
- Photos leave the house and go to the model host. The recipe README says so.
- Prompt injection through image text, such as a sign in view, reaches only the describing model's output. The pin allowlist still applies.

## Where the evidence is thin

- No candidate has been tested on Camera Module 3 photos.
- How OpenClaw handles an MCP `ImageContent` block for a text-only primary model was not traced. The workaround above avoids depending on it.
- Image token counts vary by provider and are not measured.
- Scaleway prices for gemma-4 were not read. Its pricing and docs pages block automated fetches, so the model list was read from Scaleway's docs source on GitHub.
- It is not confirmed that `view_image` and `message` accept a workspace path written by another process.

To confirm on hardware:

1. Take 20 photos of the recipe scenes.
2. Run `view_image` through each preset and score the descriptions by hand.
3. Run the 20-prompt preset test.
4. Check that the photo arrives in Discord or Telegram.

## Sources

- https://github.com/openclaw/openclaw/blob/v2026.12.14/docs/gateway/config-agents/models.md
- https://github.com/openclaw/openclaw/blob/v2026.12.14/docs/concepts/models.md
- https://github.com/openclaw/openclaw/blob/v2026.12.14/docs/gateway/config-tools/custom-providers.md
- https://github.com/openclaw/openclaw/blob/v2026.12.14/src/agents/embedded-agent-tool-media.ts
- https://openrouter.ai/google/gemma-4-26b-a4b-it
- https://openrouter.ai/mistralai/mistral-small-3.2-24b-instruct
- https://openrouter.ai/openai/gpt-oss-120b
- https://openrouter.ai/api/v1/models
- https://github.com/scaleway/docs-content/blob/main/pages/generative-apis/model-capabilities/supported-models.mdx
- https://www.scaleway.com/en/docs/generative-apis/reference-content/supported-models/
