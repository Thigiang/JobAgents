# Resume Tailoring Configuration (website)

This configuration is shared by every user of the website. The page limit and the candidate's own preferences are added below it for each run. It is not evidence of candidate skills or experience.

## Source of truth
- The source resume is the file the candidate uploaded (LaTeX or Word). The tailoring stage receives it as plain text with numbered editable lines (`SOURCE_RESUME`).
- The source resume is the authoritative baseline for candidate facts.
- Do not modify or overwrite the source resume; each tailored version is saved separately.
- Only add facts absent from the source resume when they are stated by the candidate in `VERIFIED_SUPPLEMENTAL_FACTS`.

## Page length
- Use the page limit given below. It is the length of the candidate's own resume, so the tailored version is no longer than the original.
- Preserve relevant evidence rather than deleting important qualifications solely to meet the page limit.
- If the page limit conflicts with readability or evidence preservation, explain the trade-off.

## Formatting
- The visual format comes from the candidate's own file. The workflow applies edits to it, so section headings, typography, spacing, bullet style, and overall visual design are preserved.
- Make targeted edits rather than redesigning the resume.
- Keep the document ATS-readable.
- Edits change wording, order, or inclusion of lines only; never formatting. New wording is plain text: no LaTeX, Markdown, or special formatting.

## Target roles, seniority and location
- Take these from the candidate's preferences below. If no preferences are given, tailor for the job as posted without assuming the candidate's seniority goals.
- A target seniority describes the roles sought, not a claim about the candidate's experience. Never state or imply a duration unless supported by verified dates and experience.
- Consider transferable skills from research, projects, coursework, certificates, and professional experience where relevant.
- Do not imply willingness to relocate unless the candidate has stated it. Do not misrepresent the candidate's location or work authorization. Do not add a location or availability claim unless accurate and appropriate.

## Writing style
- Professional, clear, concise, specific, and natural.
- Favor concrete descriptions of tasks, methods, tools, and documented outcomes.
- Avoid inflated language, generic corporate buzzwords, unnecessary self-promotion, and claims that cannot be defended in an interview.
- Preserve meaningful technical detail.

## Output preferences
- Return a list of targeted edits, not a rewritten resume. The workflow applies the edits to the source resume to produce the complete tailored resume and PDF.
- For each edit, include the reason, the evidence source, and whether the meaning changed; this serves as the change log. Factuality is audited separately by the workflow's automated checks and the independent auditor.
- The workflow checks every edit automatically (line quoted correctly, no new numbers, tools, or durations) and builds the resume to check the page count, reporting problems back for revision.
- The independent auditor then reviews the changed lines; its corrections are applied, or the edit is reverted, before the final file is generated.
- The candidate reviews the tailored resume and submits any application themselves.
