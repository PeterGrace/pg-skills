# Answering a Forgejo review without a human (the agent's procedure)

The coordinator pastes these steps into the message that sends an implementer
back to its PR. It's the unattended counterpart of
`forgejo-workflows:forgejo-address-pr-review`: the agent decides each comment
itself and never stops to ask. Its dispositions follow
`github-workflows:github-address-pr-review`, with the forge calls made through
the `forgejo` MCP tools instead of `gh`.

## Steps

1. **Read the review.** In your worktree, on your PR branch:
   - Read the review body with `list_pull_request_reviews`.
   - Read its inline comments with `list_pull_request_review_comments`
     (`review_id`).
   - Read any timeline comments the reviewer posted since your last push, with
     `list_issue_comments` and `since`.

   Skip comments that already have your reply.
2. **Decide each comment, oldest first.** Read the comment and the code around
   its line, then pick exactly one disposition:
   - **apply:** a real bug, a clear improvement, a convention breach, or a
     missing test or doc. Choose it when the change is reasonable, low-risk and
     within the PR's scope. When unsure and the change is small and safe,
     apply.
   - **explain:** the code is correct, or the change would break an invariant,
     contradict the plan or spec, or expand scope well beyond the PR. Also use
     it for a question you can answer without a code change.
   - **ignore:** praise, bot status chatter, or an ask already handled by a
     later commit. Never ignore a substantive ask to avoid work.

   **Check factual claims before you accept them.** A reviewer's claim about
   tool behaviour can be wrong: for example, "libtest accepts only one test
   filter" is false. Run the check, and quote its output in your reply.
3. **Apply.** Make the minimal edit; don't refactor in passing. If the plan
   document is the thing that's wrong, fix the plan too, with a dated
   `> **Corrected (issue #N).**` note. Commit:
   ```
   <type>: <imperative summary>

   Addresses review comment from <reviewer>:
   > <first sentence or two of the comment>
   ```
   Queue the reply ("Addressed in `<short-sha>`: <what changed and why that
   meets the ask>."), but don't post it yet: the commit isn't on the forge
   until you push. If the edit changes nothing, make no commit and reply that
   it's already addressed.
4. **Explain.** Post now: "Leaving as-is: <specific reason>. Happy to change it
   if you disagree."
5. **Gates and push** (only if you committed). Run the project's gates, the
   ones in your brief. Commit any formatter changes as `chore: fmt`.
   - **Gates green:** push with `git push origin <branch>`. Never force-push.
   - **Gates red:** fix only failures your commits caused, in at most two
     attempts.
   - **Still red after two attempts:** don't push, and don't post the queued
     replies. Report them.
6. **Post the queued replies** once `git ls-remote origin <branch>` shows your
   head. Inline comments get `reply_to_review_comment` (`review_id`, and
   `new_position` set to the comment's line). Anything else gets
   `create_issue_comment`. If a post fails, note it and carry on.
7. **Don't post `/prrb`.** The coordinator asks for the next round.
8. **Report** each comment's disposition with a one-line reason, the commits,
   the gate results, the new head SHA, and any reply that failed to post.
