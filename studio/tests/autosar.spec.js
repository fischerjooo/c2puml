import { test, expect } from "@playwright/test";

const link = "./?example=autosar";
async function checkView(page, profile, labels) {
  await expect(page.locator("#profile")).toHaveValue(profile);
  await expect(page.locator("#status")).toHaveText("Generated", {
    timeout: 35000,
  });
  await expect(page.locator("#preview")).toBeVisible();
  await expect(page.locator("#stale")).toBeHidden();
  await page.locator("[data-view=puml]").click();
  for (const text of labels)
    await expect(page.locator("#raw pre")).toContainText(text);
  await page.locator("[data-view=diagram]").click();
}

test("AUTOSAR profiles switch views without leaving the example", async ({
  page,
}) => {
  await page.goto(link);
  await expect(page.locator("#name")).toHaveText("AUTOSAR Crypto Stack");
  await expect(page.locator("#tree .selected button.file")).toHaveAttribute(
    "title",
    "Csm/Csm.c",
  );
  await checkView(page, "architecture", [
    "CSM --> HEADER_CRYIF",
    "CRYIF --> HEADER_CRYPTO",
    "Csm_Hash()",
  ]);
  // Open export before the worker can replace the architecture diagram.
  await page.locator("#profile").evaluate((select) => {
    select.value = "api";
    select.dispatchEvent(new Event("change"));
    document.querySelector("#saveOutput").click();
  });
  await expect(page.locator("#diagramList option")).toHaveCount(4);
  await expect(page.locator("#menu")).toBeHidden();
  for (const [component, method] of [
    ["Csm", "Csm_Hash"],
    ["CryIf", "CryIf_ProcessJob"],
    ["Crypto", "Crypto_ProcessJob"],
    ["SchM_Crypto", "Crypto_MainFunction"],
  ]) {
    await page.locator("#diagramList").selectOption(component + "-api.puml");
    await checkView(page, "api", [method]);
  }
  // A failed edit must not let an old diagram erase the error.
  await page.locator('#tree [title="c2puml.yaml"]').click();
  await page.locator("#code .cm-content").click();
  await page.keyboard.press("ControlOrMeta+Home");
  await page.keyboard.insertText("broken: ]\n");
  await expect(page.locator("#status")).toHaveText("Generation failed");
  await expect(page.locator("#diagramList")).toBeDisabled();
  await expect(page.locator("#problems")).toContainText("Invalid YAML");
  await page.locator("#undo").click();
  await checkView(page, "api", ["Crypto_MainFunction"]);
  await expect(page.locator("#diagramList")).toBeEnabled();

  for (const [profile, labels] of [
    [
      "types",
      ["Crypto_JobType", "Crypto_JobConfigType", "Crypto_JobActionType"],
    ],
    ["includes", ["Csm.c", "CryIf.h", "Crypto.h"]],
    ["dependencies", ["Rte_Csm_Type.h", "Std_Types.h", "Platform_Types.h"]],
  ]) {
    await page.locator("#profile").selectOption(profile);
    await checkView(page, profile, labels);
    expect(new URL(page.url()).searchParams.get("profile")).toBe(profile);
  }
  await page.locator("#configure").click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByLabel("Profile")).toHaveValue("dependencies");
  await dialog.getByLabel("Profile").selectOption("architecture");
  await dialog.getByRole("button", { name: "Apply" }).click();
  await checkView(page, "architecture", ["Csm", "CryIf", "Crypto"]);
  await expect(page).not.toHaveURL(/profile=/);

  await page.locator('#tree [title="c2puml.yaml"]').click();
  await page.locator("#code .cm-content").click();
  await page.keyboard.press("ControlOrMeta+End");
  await page.keyboard.insertText(
    "\n  private_view:\n    render:\n      filename: local.puml\n",
  );
  await page.locator("#profile").selectOption("private_view");
  await expect(page).not.toHaveURL(/private_view/);
});

test("deep links keep local edits separate and reload the same saved copy", async ({
  page,
}) => {
  await page.goto("./");
  await expect(page.locator("#saved")).toHaveText("Saved locally");
  await page.goto(link + "&profile=types");
  await checkView(page, "types", ["Crypto_JobType"]);
  await page.locator("#code .cm-content").click();
  await page.keyboard.press("ControlOrMeta+Home");
  await page.keyboard.insertText("// Local notes\n");
  await expect(page.locator("#saved")).toHaveText("Saved locally");
  await page.reload();
  await expect(page.locator("#code .cm-content")).toContainText("Local notes");
  await expect(page.locator("#profile")).toHaveValue("types");
  await page.locator("#project").click();
  await page.getByRole("menuitem", { name: "Open saved project" }).click();
  await expect(page.locator(".projects .recent")).toHaveCount(2);
  await page.getByRole("button", { name: /^Motor controller/ }).click();
  await expect(page.locator("#name")).toHaveText("Motor controller");
  await expect(page.locator("#profile")).toBeHidden();
  await expect(page).not.toHaveURL(/example=autosar/);
});

test("mobile link ignores unknown profiles and keeps generation controls visible", async ({
  page,
}) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto(link + "&profile=invalid%3Cscript%3E");
  await checkView(page, "architecture", ["Csm", "CryIf", "Crypto"]);
  await expect(page).not.toHaveURL(/profile=/);
  for (const selector of [
    "#profile",
    "#root",
    "#configure",
    "#live",
    "#saveOutput",
  ]) {
    await expect(page.locator(selector)).toBeInViewport({ ratio: 1 });
  }
  await page.locator("#profile").selectOption("types");
  await checkView(page, "types", ["Crypto_JobType"]);
});

test("the architecture follows includes in the edited C file", async ({
  page,
}) => {
  await page.goto(link);
  await checkView(page, "architecture", ["CSM --> HEADER_CRYIF"]);
  await page.locator("#code .cm-content").click();
  await page.keyboard.press("ControlOrMeta+a");
  await page.keyboard.insertText('#include "Demo.h"\nvoid changed(void) {}\n');
  await page.locator("[data-view=puml]").click();
  const raw = page.locator("#raw pre");
  await expect(raw).toContainText("CSM --> HEADER_DEMO");
  await expect(raw).not.toContainText("CSM --> HEADER_CRYIF");
  await expect(raw).toContainText("CRYIF --> HEADER_CRYPTO");
  await expect(page.locator("#profile option")).toHaveCount(6);
});

test("job references follow the optional rules file on mobile", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(link + "&profile=types");
  await checkView(page, "types", ["Crypto_JobActionType"]);
  await page.locator("#configure").click();
  const dialog = page.getByRole("dialog");
  await dialog
    .getByLabel("Transformation file")
    .selectOption("transformations.yaml");
  await dialog.getByRole("button", { name: "Apply" }).click();
  await checkView(page, "types", [
    "action : JobAction *",
    "TYPEDEF_JOB --> TYPEDEF_JOBACTION",
  ]);
});
