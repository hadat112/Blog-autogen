# Facebook Part 1 and complete story

User scope: Part 1 starts with the hook, is about 1,000 words and ends at a suspenseful unresolved moment, ready to copy as a Facebook caption. Replace Hook / Copy hook with Part 1 / Copy Part 1. Content and Copy content retain the entire story, including Part 1 and Part 2.

The full-story target remains 3,000 words by default. Part 1 is a prefix of that total, not another 1,000 words added to it. For shorter total targets, reserve room for a continuation by reducing the Part 1 target to at most two-thirds of the total. Outline planning specifies a concrete Part 1 cliffhanger, while the fingerprint continues to describe the complete plot and ending.

The writer returns title, part_1 and part_2 in one request. Backend composition prepends the selected hook if needed, joins the two parts with a blank line, and stores an explicit short hook plus part_1, part_2, story and caption. Caption equals Part 1. Validate nonempty continuation, verbatim prefix and a generous 80–120% word-count tolerance around the Part 1 target; reject malformed output instead of silently presenting an unsuitable caption. No full-story rewrite or extra model call is required for splitting.

Independent QA receives title, explicit short hook and language only. Prefix-only hook repairs update Part 1 and the full story together while preserving Part 2 exactly. The final split is validated after repair. Novelty comparison reads the explicit short hook so 1,000-word captions never enter novelty reviewer context.

Existing saved stories are not regenerated or modified automatically. The UI shows a clearly labeled local opening excerpt near 1,000 words for legacy stories without saved parts; it cannot promise a suspenseful ending. Already cached older writes can finish with legacy data. A later requested revision uses the new two-part contract. The Part 1 panel has a compact scrolling text area, visible copy action and word count. The full content reader and fixed Publish/composer stay in place.

No new test runs or paid generation, per the user's standing instruction. Compile/build, static review and refresh the local application. Keep publication as the existing explicit WordPress action; Facebook posting remains copy/paste by the user.
