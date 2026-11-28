#let data = json("manifest.json")
#let ink = rgb("173044")
#let muted = rgb("536879")
#let accent = rgb("236e84")

#set document(title: "Anki image-search comparison", author: "Anki Flashcards Factory")
#set page(
  paper: "a4",
  flipped: true,
  margin: (x: 10mm, top: 9mm, bottom: 10mm),
  footer: text(size: 6.5pt, fill: muted)[
    #grid(columns: (1fr, auto),
      [Anki image-search benchmark · #data.run_id · Click any image for its source],
      context [#counter(page).display() / #data.notes.len()],
    )
  ],
)
#set text(font: "Arial", size: 8pt, fill: ink)
#set par(leading: 0.4em)

#let short(value, length) = {
  if value.len() > length { value.slice(0, length - 1) + "…" } else { value }
}

#let linked(url, body) = if url == "" { body } else { link(url, body) }

#let picture(cell) = {
  if cell.path == "" {
    align(center + horizon, text(size: 7pt, fill: muted, cell.message))
  } else {
    stack(
      dir: ttb,
      spacing: 0.7mm,
      linked(cell.url, image(cell.path, width: 100%, height: 23.2mm, fit: "contain")),
      text(size: 5.8pt, fill: muted)[
        #linked(cell.creator_url, short(cell.creator, 27)) \
        #linked(cell.license_url, short(cell.license, 30))
      ],
    )
  }
}

#let strip(cells, label) = stack(
  dir: ttb,
  spacing: 0.7mm,
  text(size: 6.8pt, weight: "bold", fill: accent, label),
  grid(
    columns: (1fr,) * cells.len(),
    column-gutter: 1.5mm,
    ..cells.enumerate().map(((rank, cell)) => stack(
      dir: ttb,
      spacing: 0.3mm,
      text(size: 5.8pt, fill: muted)[#(rank + 1)],
      picture(cell),
    )),
  ),
)

#for (index, note) in data.notes.enumerate() {
  if index > 0 { pagebreak() }
  // Keep the complete note together; all table rows have fixed, tested dimensions.
  block(breakable: false)[
    #block(height: 24mm, width: 100%)[
      #grid(
        columns: (1fr, 37mm),
        column-gutter: 5mm,
        [
          #text(size: 7pt, weight: "bold", fill: accent)[IMAGE SEARCH / NOTE #(index + 1)] \
          #text(size: 22pt, weight: "bold", note.word) \
          #text(size: 10pt, note.translation) \
          #text(size: 6.5pt, fill: muted)[Note ID: #note.note_id · Existing image at right]
        ],
        if note.reference != "" {
          image(note.reference, width: 37mm, height: 23mm, fit: "contain")
        } else {
          text(size: 7pt, fill: muted)[No reference image]
        },
      )
    ]
    #v(1.5mm)
    #block(height: 10mm)[
      #text(size: 8pt)[*Direct:* #note.direct_query #h(5mm) *#note.prepared_label:* #note.prepared_query] \
      #text(size: 6.3pt, fill: muted)[#short(note.method, 155) · Provider order retained · Pexels excluded]
    ]
    #if data.provider_count == 2 and data.images_per_search > 3 {
      table(
        columns: (24mm, 1fr),
        rows: (73mm, 73mm),
        inset: (x: 1.3mm, y: 0.8mm),
        align: (center + horizon, left + horizon),
        stroke: 0.4pt + rgb("c7d8e0"),
        fill: (x, y) => if x == 0 { rgb("eaf2f5") } else { white },
        ..note.rows.map(row => (
          text(size: 9pt, weight: "bold", fill: accent, row.provider),
          stack(
            dir: ttb,
            spacing: 1.8mm,
            strip(row.cells.slice(0, data.images_per_search), "DIRECT / stored English"),
            strip(row.cells.slice(data.images_per_search), upper(note.prepared_label) + " / locally generated"),
          ),
        )).flatten(),
      )
    } else { table(
      columns: (24mm, 1fr, 1fr, 1fr, 1fr, 1fr, 1fr),
      rows: (8mm, 34.5mm, 34.5mm, 34.5mm, 34.5mm),
      inset: (x: 1.2mm, y: 1mm),
      align: center + horizon,
      stroke: (x, y) => (
        left: if x == 4 { 1pt + accent } else { 0.35pt + rgb("d3dfe5") },
        rest: 0.35pt + rgb("d3dfe5"),
      ),
      fill: (x, y) => if y == 0 { ink } else if x == 0 { rgb("eaf2f5") }
        else if calc.odd(y) { white } else { rgb("f7fafb") },
      ..("SOURCE", "DIRECT 1", "DIRECT 2", "DIRECT 3", "MEANING 1", "MEANING 2", "MEANING 3").map(
        label => text(fill: white, size: 7pt, weight: "bold", label)
      ),
      ..note.rows.map(row => (
        text(size: 8pt, weight: "bold", fill: accent, row.provider),
        ..row.cells.map(cell => picture(cell)),
      )).flatten(),
    ) }
  ]
}
