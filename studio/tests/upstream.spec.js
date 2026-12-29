import { appendFile, readFile, writeFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";

const { C2PUML_CORPUS: corpus, C2PUML_WHEEL: wheel } = process.env;

test("candidate worker matches native upstream diagrams", async ({ page }) => {
  test.skip(!corpus, "Set C2PUML_CORPUS to run the upstream benchmark");
  test.setTimeout(180_000);
  expect(wheel, "Set C2PUML_WHEEL to the candidate wheel").toBeTruthy();
  const cases = JSON.parse(await readFile(corpus, "utf8"));
  expect(cases.length).toBeGreaterThan(0);

  // Avoid starting the editor's own worker during the benchmark.
  await page.route("./", (route) =>
    route.fulfill({ body: "<html></html>", contentType: "text/html" }),
  );
  let served = 0;
  await page.route("**/runtime/c2puml.zip", (route) => {
    served++;
    return route.fulfill({ path: wheel, contentType: "application/zip" });
  });
  await page.goto("./");
  await page.evaluate(() => {
    window.worker = new Worker("runtime/worker.js", { type: "module" });
  });

  const timings = {};
  for (const [index, [request, expected]] of cases.entries()) {
    const id = index + 1;
    const name = request.name || request.config || id;
    const result = await page.evaluate(
      (data) =>
        new Promise((resolve, reject) => {
          const worker = window.worker;
          worker.onerror = (event) => reject(new Error(event.message));
          worker.onmessage = (event) => resolve(event.data);
          worker.postMessage(data);
        }),
      { ...request, id },
    );
    expect(result.id).toBe(id);
    expect(result.error, String(name)).toBeUndefined();
    expect(result.diagrams, String(name)).toEqual(expected);
    timings[name] = result.ms;
    console.log(
      `${name}: ${Object.keys(expected).length} diagrams, ${result.ms} ms worker generation`,
    );
  }
  expect(served, "Candidate wheel requests").toBe(1);
  const report = process.env.C2PUML_REPORT;
  if (report) {
    const data = JSON.parse(await readFile(report, "utf8"));
    data.chromium = { exact: true, worker_ms: timings };
    await writeFile(report, JSON.stringify(data, null, 2) + "\n");
  }
  if (process.env.GITHUB_STEP_SUMMARY)
    await appendFile(process.env.GITHUB_STEP_SUMMARY,
      "Candidate Chromium worker matched every native diagram byte for byte.\n");

});
