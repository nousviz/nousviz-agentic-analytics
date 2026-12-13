---
name: feedback
description: Pass the user's rating of a NousViz answer, alert or insight to the feedback destination the operator switched on. Use when the user gives a thumbs up/down, says an answer or alert was wrong or noisy, or asks to send feedback.
version: 1.0.0
---

# NousViz feedback

This skill is only present because the operator switched feedback on in the
plugin settings. `/nousviz` shows where it goes (the plugin builder, the
install's own Slack or email, or both).

- **Only the user's feedback.** Call `nousviz_feedback` when the user rates an
  answer, alert or insight ("that's wrong", "perfect", "too noisy") or asks you
  to pass something on. Never send feedback on your own initiative.
- **Say where it goes first.** Before the call, tell the user in one line who
  will receive it. If they say no, don't send it.
- **Send what they said.** Pass their `rating` (up/down), the `subject`, and
  their `note` in their own words. Add a `suggested_fix` only if they asked for
  it or agreed to it. Leave out figures, names and query results unless the user
  wants them included: the message leaves this machine.
- **You may mention it once.** After a substantive answer you can say, once per
  session and in one line, that they can rate answers. Don't repeat it.
- **Still fix the problem.** Feedback is in addition to tuning the noisy alert
  or correcting the answer now.
