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
const quarterCsv = "Van (datum);Van (tijdstip);Tot (datum);Tot (tijdstip);Register;Volume\n01-12-2026;00:00;01-12-2026;00:15;Afname;0,25\n01-12-2026;00:00;01-12-2026;00:15;Injectie;0,1";
const csvData = await prepareContactCsv(new File([quarterCsv], "fluvius.csv"), extractCsvForStorage);
const withCsvId = await submitContactLead(form, { baseUrl, csvData });
const withCsv = await read(`leads/${withCsvId}`);
assert.equal(withCsv.status.stringValue, "hot_lead");
assert.equal(withCsv.csvDataGranularity.stringValue, "quarter");
assert.equal(withCsv.csvDailyCompact.mapValue.fields.afname.arrayValue.values[0].doubleValue, 0.25);
assert.equal(withCsv.csvQuarterCompact.mapValue.fields.whBase64.stringValue.length, 512);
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
