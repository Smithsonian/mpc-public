// The public assignments file changes independently of documentation releases.
async function loadProgramCodes() {
  const container = document.getElementById("program-codes-table");
  const source = document.getElementById("program-codes-source");
  if (!container || !source) return;

  container.textContent = "Loading program codes…";
  try {
    const response = await fetch(source.href, { cache: "no-cache" });
    if (!response.ok) throw new Error(response.statusText);
    const programs = await response.json();
    const columns = [
      ["Observatory", "observatory_code"],
      ["Single character program code", "program_code"],
      ["Progressive number", "program_code_progressive_number"],
      ["Double character program code", "program_code_base62"],
      ["Contact", "contact_name"],
      ["Additional coinvestigators", "additional_coinvestigators"],
    ];
    const table = document.createElement("table");
    table.createCaption().textContent = "Assigned program codes";
    const header = table.createTHead().insertRow();
    for (const [label] of columns) {
      const cell = document.createElement("th");
      cell.scope = "col";
      cell.textContent = label;
      header.append(cell);
    }
    const body = table.createTBody();
    for (const program of programs) {
      const row = body.insertRow();
      for (const [, key] of columns) {
        row.insertCell().textContent = program[key] ?? "";
      }
    }
    container.replaceChildren(table);
  } catch {
    container.textContent = "The program codes table could not be loaded. Use the download links above.";
  }
}

loadProgramCodes();
