// The privacy page: what the site keeps, who else sees it, and how to delete it. Open to everyone (no login),
// so people can read it before signing up. Keep it in step with what the code actually does.
import type { ReactNode } from "react";
import { Link } from "react-router";

import { useMe } from "../auth";
import { Card } from "../components/ui";

const UPDATED = "December 30, 2026";
// Where people write with privacy questions. Leave empty to show only the in-app options.
const CONTACT_EMAIL = "";

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-2">
      <h2 className="text-lg font-semibold text-slate-900">{title}</h2>
      {children}
    </section>
  );
}

export default function PrivacyPage() {
  const { data: user } = useMe();
  return (
    <div className="mx-auto max-w-2xl px-4 py-10">
      <Link to={user ? "/jobs" : "/login"} className="mb-6 inline-flex items-center gap-2 font-semibold text-slate-900">
        <img src="/favicon.svg" alt="" className="h-7 w-7" />
        JobAgents
      </Link>
      <Card className="space-y-6 p-6 text-sm leading-6 text-slate-700 sm:p-8">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Privacy</h1>
          <p className="text-slate-500">Last updated {UPDATED}</p>
        </div>

        <p>
          JobAgents is a small beta run by one person. It finds job postings, checks how well they fit you, and
          helps you tailor your resume. This page explains, in plain words, what it keeps about you and why.
        </p>

        <Section title="What we keep">
          <ul className="list-disc space-y-1 pl-5">
            <li><strong>Your account:</strong> your email address and a scrambled form (a hash) of your password. We
              can't see your password.</li>
            <li><strong>Your resumes:</strong> the files you upload and the text read from them.</li>
            <li><strong>Your profile:</strong> your search settings, preferences and the extra facts you add.</li>
            <li><strong>Application details</strong>, if you fill them in: name, contact details, links and your
              answers to common questions.</li>
            <li><strong>Your work on the site:</strong> job scores, saved jobs, tailored resumes and drafts.</li>
            <li><strong>Usage records:</strong> when you log in and how much AI each request used, so we can show
              your monthly credit and keep costs in check.</li>
            <li><strong>Server logs:</strong> IP addresses and the pages requested, kept for a short time for
              security and to fix problems.</li>
          </ul>
        </Section>

        <Section title="Who else sees it">
          <ul className="list-disc space-y-1 pl-5">
            <li>
              <strong>Anthropic</strong> (the company that makes Claude) receives your resume text, profile facts and
              the job posting when you score jobs, tailor a resume or draft an answer. It's used to produce the result
              you asked for. Anthropic's terms for this kind of use say it doesn't train its models on this data. See
              Anthropic's <a className="text-blue-700 hover:underline" href="https://www.anthropic.com/legal/privacy"
              target="_blank" rel="noreferrer">privacy policy</a>.
            </li>
            <li>
              <strong>Amazon Web Services</strong> hosts the site. Your data is stored on its servers in the United
              States (Ohio), encrypted when stored and sent only over secure connections.
            </li>
            <li><strong>Cloudflare</strong> provides the domain name. It doesn't see your data.</li>
          </ul>
          <p>
            We don't sell your data, show ads or use tracking or analytics tools. The only cookie is the one that keeps
            you logged in. JobAgents never sends your resume or details to an employer: you submit every application
            yourself.
          </p>
        </Section>

        <Section title="Deleting your data">
          <p>
            You can delete a resume at any time on the Profile page. To delete everything, use{" "}
            <strong>Delete account</strong> on the Account page: your account, resumes, profile and all your work are
            removed right away. Database backups are kept for up to 7 days, so a copy can last that long before it is
            gone too. The usage records stay, but without anything that links them to you.
          </p>
        </Section>

        <Section title="Keeping it safe">
          <p>
            Passwords are stored only as strong hashes, files are kept in private storage, and the database can't
            be reached from the internet. No system is perfectly secure, so please don't upload anything you
            wouldn't put on a resume, such as government ID numbers.
          </p>
        </Section>

        <Section title="Questions">
          <p>
            {CONTACT_EMAIL ? (
              <>Write to <a className="text-blue-700 hover:underline" href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</a>.{" "}</>
            ) : (
              <>Ask the person who invited you to the beta.{" "}</>
            )}
            If this page changes in an important way, we'll tell you on the site.
          </p>
        </Section>
      </Card>
    </div>
  );
}
