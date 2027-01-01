# Design a Wearable Client Prototype

## Learn the platform before proposing features

- Read the installed platform UI skill, the official design specification and the reference material the user supplied before asking design questions or drawing a screen. A question the supplied material already answers tells the user the material was not read.

- Establish the runtime limits first, covering whether the app runs only in the foreground, whether it can sync or receive while closed, how notifications reach it, and what a watchface, module or system registration would change. Do not design background behaviour the platform cannot provide.

- Separate what the companion phone or server does from what the wearable does. Put heavy parsing, storage, network work and image shrinking on the companion, and keep the wearable to display, input and small cached state within its memory and link speed.

- Treat a reference project as bounded evidence. Record which parts the user allows reusing, which parts are learning only, and which protocol, handshake, structure or interface must be designed again, and pause any source the user says is stale until they refresh it.

## Align from the reference screens, not from habit

- Inventory the reference screenshots screen by screen before proposing a layout, noting where identity, status, navigation and actions actually sit in the product being adapted. Do not move an element to a drawer or sidebar because that is a common pattern when the reference keeps it on the conversation screen.

- Ask only the choices the platform and reference leave open, and state the constraint behind each choice. Approval scope, timeout behaviour and conversation ownership follow the main client unless the platform forces a difference, so confirm that parity instead of inventing a reduced wearable rule.

- Design navigation for the actual screen shape and gestures. On a narrow tall display, a full screen section page reached by swipe can replace a squeezed sidebar, and a gesture the platform reserves can be reassigned only when the user agrees it is not required.

- Degrade rich content by type instead of forcing parity. Show a complete reply at once when streaming refresh costs too much, fold code behind a tappable summary, highlight links without promising to open them, load a compressed image only on tap, and replace cards or tables the device cannot render with a clear placeholder that points to the phone.

## Build with the named design system

- Use the design skill and specification the user named for spacing, type sizes, corner radius, safe areas and component shapes. A prototype drawn from model habit while a named specification sits installed is a failed prototype, however tidy it looks enlarged.

- Use the agreed open source icon library for every icon, at the weight and size the specification sets. Never substitute emoji for interface icons, and fetch the official app icon asset itself when the user asks for the original rather than redrawing it.

- Keep every control inside the safe area with visible margin from the bezel and rounded corners, and size identity elements to the share of the screen the user specified. A small avatar pinned to the top with the name overlapping its lower edge is a different design from a large centred avatar block, and the difference is the requirement.

- Let transient status replace the element the user named, such as thinking or replying text taking the name position, instead of adding another row that steals reading space.

## Check at real size before showing it

- Render every screen at the target resolution and inspect it scaled to the physical device size before delivery. Text and targets that read well in a large preview and vanish at real size are not ready.

- Screenshot each screen and check it against the aligned specification item by item, covering icon source, safe area margins, element sizes, placement, status behaviour and navigation. Iterate on what the screenshot shows and repeat until the check passes, instead of sending the first draft for the user to review.

- Make the prototype operable where interaction is the question, so the user can tap through the flow and judge the logic, not only the look.

- Say what was checked at real size, what still needs the physical device, and which screens remain unverified. A browser preview proves layout, not on device rendering, input or link behaviour.

## Available connectors

- Use `muse.connector_search` to find other connectors and `muse.skill_search` to find related skills.

- If nothing here fits, look on the web for a maintained API or MCP server and set it up with [Custom Connectors and MCPs](/opt/muse/skills/custom-connector-setup/SKILL.md), or build a custom connector.

## Alternatives for better results

- Build one screen to specification first and get its scale and spacing accepted before drawing the remaining screens in the same wrong scale.

- Keep a short specification checklist beside the prototype and tick each settled detail against a screenshot, so a later version cannot silently lose an earlier decision.
