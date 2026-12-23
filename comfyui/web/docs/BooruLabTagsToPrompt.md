# Tags to Prompt (BooruLab)

Each post's tags as a prompt, grouped by category in the site's order, as a tag file beside the post would hold them.

## Inputs

- **posts**: from Posts, Posts from Site Search, or Load Images (whose posts match its images).
- **syntax**: whose prompt syntax to escape for. A tag like `3d_(artwork)` must be written `3d \(artwork\)`, or ComfyUI reads the brackets as weight.
  - **comfyui** escapes `( )`.
  - **a1111** escapes `( ) [ ]`.
  - **prompt_control** escapes `\ ( ) [ ] : | < > #`.
  - **none** leaves them as they are.
- **topical_only**: leave out what describes the file rather than its subject: meta tags, and labels such as `conditional_dnp`.
- **underscores_to_spaces**: write `red car` rather than `red_car`.
- **leave_out**: tags to leave out, separated by commas, where `*` matches anything (`*_(artwork)`).
- **before_artist**: text before each artist's name, such as `by `, so the artist is not read as a subject.
- **rating**: begin with the post's rating, in the site's words.

## Output

- **prompts**: one prompt per post.
