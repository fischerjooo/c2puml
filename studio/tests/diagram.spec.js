import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";

test.beforeEach(async ({ page }) => {
  await page.goto("./");
  await page.evaluate(async () => {
    const url = new URL("diagram/index.js", document.baseURI);
    window.renderer = await import(url.href);
  });
});

test("renders committed class and component outputs as decodable SVG", async ({
  page,
}) => {
  for (const [name, label, edges] of [
    ["packet", "sequence : unsigned int", 2],
    ["packet-time", "time_ms : unsigned long", 2],
    ["pump-api", "SetSpeed(rpm: unsigned int) : void", 3],
    ["system", "Monitor_IsRunning()", 2],
  ]) {
    const puml = await readFile(
      new URL(`../../tests/golden/${name}.puml`, import.meta.url),
      "utf8",
    );
    const result = await page.evaluate(async (source) => {
      const svg = await window.renderer.renderDiagram(source);
      const root = new DOMParser().parseFromString(
        svg,
        "image/svg+xml",
      ).documentElement;
      const image = new Image();
      image.src = URL.createObjectURL(
        new Blob([svg], { type: "image/svg+xml" }),
      );
      await image.decode();
      URL.revokeObjectURL(image.src);
      return {
        label: root.textContent,
        nodes: root.querySelectorAll("g.entity").length,
        edges: root.querySelectorAll("g.link path").length,
        width: image.naturalWidth,
      };
    }, puml);
    expect(result.label).toContain(label);
    expect(result.nodes).toBe(3);
    expect(result.edges).toBe(edges);
    expect(result.width).toBeGreaterThan(100);
    if (name === "packet") expect(result.label).not.toContain("time_ms");
  }
});

test("reports invalid PlantUML and recovers after cancellation", async ({
  page,
}) => {
  const result = await page.evaluate(async () => {
    const { renderDiagram, cancelDiagram } = window.renderer;
    const broken = await renderDiagram(
      "@startuml\nbroken ==== source ; 34!\n@enduml",
    ).catch((error) => error.message);
    const pending = renderDiagram("@startuml\nclass Unused\n@enduml").catch(
      (error) => error.name,
    );
    cancelDiagram();
    const svg = await renderDiagram(
      "@startuml\n!theme cerulean\nclass Latest\n@enduml",
    );
    return { broken, cancelled: await pending, svg };
  });
  expect(result.broken).toMatch(/PlantUML line 2: .*Syntax Error/i);
  expect(result.cancelled).toBe("AbortError");
  expect(result.svg).toContain(">Latest<");
  expect(result.svg).not.toContain("Unused");
});

test("keeps local previews and SVG exports free of external resources", async ({
  page,
  context,
}) => {
  const requests = [];
  await context.route("https://example.invalid/**", async (route) => {
    requests.push(route.request().url());
    await route.abort();
  });
  const result = await page.evaluate(async () => {
    const { renderDiagram } = window.renderer;
    const blocked = await renderDiagram(
      "@startuml\n!include https://example.invalid/theme.puml\n@enduml",
    ).catch((error) => error.message);
    const svg = await renderDiagram(
      "@startuml\nclass Module [[https://example.invalid/]]\n@enduml",
    );
    return { blocked, svg };
  });
  expect(result.blocked).toMatch(/disabled/);
  expect(result.svg).toContain(">Module<");
  expect(result.svg).not.toMatch(
    /example\.invalid|href=|plantuml-src|<script/i,
  );
  expect(requests).toEqual([]);
});
