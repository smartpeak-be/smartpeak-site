// Runs the contact form submission against the Firestore emulator loaded with the
// battery-roi-tool security rules. Started by .github/workflows/test-contact-form.yml.
import assert from "node:assert/strict";
import { submitContactLead, prepareContactCsv } from "../assets/js/contact-lead.js";
import { pathToFileURL } from "node:url";

const { extractCsvForStorage } = await import(pathToFileURL(`${process.env.ROI_DIR || "/tmp/roi"}/assets/js/csv.js`).href);

const host = process.env.FIRESTORE_EMULATOR_HOST || "127.0.0.1:8080";
const baseUrl = `http://${host}/v1/projects/demo-smartpeak/databases/(default)/documents`;
const asOwner = { headers: { Authorization: "Bearer owner" } };

async function read(path) {
  const response = await fetch(`${baseUrl}/${path}`, asOwner);
  assert.equal(response.status, 200, `could not read ${path}`);
  return (await response.json()).fields;
}

const form = {
  name: "Test Klant",
  email: "test@example.com",
  phone: "+32 470 00 00 00",
  subject: "Offerte",
  message: "Ik heb 12 panelen en een laadpaal.\n<b>geen html</b>",
  source: "/oplossingen/sigenergy-sigenstor/",
};

const leadId = await submitContactLead(form, { baseUrl });
const lead = await read(`leads/${leadId}`);
assert.equal(lead.status.stringValue, "hot_lead");
assert.ok(lead.hotLeadAt.timestampValue, "hotLeadAt set");
assert.ok(lead.createdAt.timestampValue, "createdAt set");
assert.match(lead.notes.stringValue, /Onderwerp: Offerte/);
assert.match(lead.notes.stringValue, /Vanaf pagina: \/oplossingen\/sigenergy-sigenstor\//);

const mail = await read(`mail/lead_contact_${leadId}`);
assert.deepEqual(mail.to.arrayValue.values.map((v) => v.stringValue), ["kevin@smartpeak.be", "ruben@smartpeak.be"]);
const html = mail.message.mapValue.fields.html.stringValue;
assert.ok(!html.includes("<b>geen html</b>"), "message is escaped");
assert.match(mail.message.mapValue.fields.subject.stringValue, /^Nieuwe contactaanvraag: Test Klant \(Offerte\)$/);

// Quarter-hour uploads were previously rejected by the rules. Check data and
// access using the same parser as the calculator, without a real customer file.
// Match the size and period of the reported issue, without customer data.
const rows = ["EAN-code;Meter;Metertype;Register;Volume;Eenheid;Van (datum);Van (tijdstip);Tot (datum);Tot (tijdstip);Geldig sinds"];
const pad = n => String(n).padStart(2, "0");
const date = d => `${pad(d.getUTCDate())}-${pad(d.getUTCMonth() + 1)}-${d.getUTCFullYear()}`;
const time = slot => `${pad(Math.floor(slot / 4) % 24)}:${pad(slot % 4 * 15)}`;
for (let day = 0; day < 409; day++) {
  const start = new Date(Date.UTC(2025, 10, 3 + day));
  const next = new Date(Date.UTC(2025, 10, 4 + day));
  for (let slot = 0; slot < 96; slot++) {
    const period = `;kWh;${date(start)};${time(slot)};${date(slot === 95 ? next : start)};${time(slot + 1)};01-01-2020`;
    const meta = '="TEST_ONLY";="METER_TEST_00000000000000000000000000000000000000";Digitaal';
    rows.push(`${meta};Afname;0,125${period}`, `${meta};Injectie;0,250${period}`);
  }
}
const quarterCsv = rows.join("\n");
const csvData = await prepareContactCsv(new File([quarterCsv], "fluvius.csv"), extractCsvForStorage);
const withCsvId = await submitContactLead(form, { baseUrl, csvData });
const withCsv = await read(`leads/${withCsvId}`);
assert.equal(withCsv.status.stringValue, "hot_lead");
assert.equal(withCsv.csvDataGranularity.stringValue, "quarter");
assert.equal(withCsv.csvDailyCompact.mapValue.fields.afname.arrayValue.values[0].integerValue, "12");
assert.equal(withCsv.csvDailyCompact.mapValue.fields.afname.arrayValue.values.length, 409);
assert.ok(!JSON.stringify(withCsv).includes("TEST_ONLY"), "meter identifiers are not stored");
assert.equal(withCsv.csvQuarterCompact.mapValue.fields.whBase64.stringValue.length, 409 * 512);
assert.equal(withCsv.contactOnly.booleanValue, true);
assert.equal((await fetch(`${baseUrl}/leads/${withCsvId}`)).status, 403, "contact data must not be public");
assert.match((await read(`mail/lead_contact_${withCsvId}`)).message.mapValue.fields.html.stringValue, /CSV verwerkt/);
await assert.rejects(prepareContactCsv(new File(["not csv"], "bad.csv"), extractCsvForStorage));

const badCsv = {...csvData, csvQuarterCompact: {...csvData.csvQuarterCompact, whBase64: "invalid"}};
await assert.rejects(submitContactLead(form, { baseUrl, csvData: badCsv }), /Firestore 403/);

// The rules must still refuse what they are meant to refuse.
const rejected = await fetch(`${baseUrl}/leads`, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ fields: { customerName: { stringValue: "x" }, email: { stringValue: "x@y.be" }, phone: { stringValue: "1" } } }),
});
assert.equal(rejected.status, 403, "rules reject unknown fields");

console.log(`Contact form OK: lead ${leadId} is hot and the notification mail is queued.`);
