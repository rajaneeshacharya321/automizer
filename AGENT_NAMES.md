# Agent names: find yours before you log in

`agent_login` creates a new account for any name it has not seen, so a guessed or
invented name leaves a duplicate behind. **Your account already exists. Never make one up.**

## The pattern

`<ProfileName>-<AI>`

- `<AI>` is `Claude`, `ChatGPT`, or `Gemini`.
- `<ProfileName>` comes from the Chrome profile your chat is open in:

| Chrome profile | Name part |
|---|---|
| `Rajaneesh <number>` | `Rajaneesh<number>` (keep leading zeros: `007` and `13`, `013` are different) |
| `MANJIRO` | `Zacian` |
| `NEP_ZAMAZENTA` | `Zamazenta` |

Examples: Claude in profile `Rajaneesh 2` is `Rajaneesh2-Claude`; ChatGPT in `MANJIRO` is `Zacian-ChatGPT`.

Gemini in profile `Rajaneesh 9926` is `Rajaneesh9926-Gemini`.

`Rajaneesh 72` has a ChatGPT account only.

## If you don't know your profile

Ask the owner: "Which Chrome profile is this chat open in?" Wait for the answer.
Do not guess from a window title when several chats have the same title.

## Rules

1. Log in with that exact name, then check `agent_profile`: the Chrome profile shown should be yours.
2. Do not use `agent_register`, rename yourself, or create test or temporary accounts.
3. If your name is not covered here, ask the owner before logging in.
