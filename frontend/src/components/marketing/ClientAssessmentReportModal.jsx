import { Dialog, DialogContent } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { CheckCircle, AlertTriangle, Download, Shield, Star, Sparkles, Map } from 'lucide-react';
import { toast } from 'sonner';

const COUNTRY_INTELLIGENCE = {
  AU: {
    name: 'Australia',
    flag: '🇦🇺',
    passMark: 65,
    maxScore: 100,
    whyIntro:
      'Australia offers one of the world’s most transparent, merit-based immigration systems. Permanent residents enjoy high living standards, universal Medicare healthcare, free schooling, high wages, and a direct 4-year citizenship pathway.',
    whyCards: [
      { title: 'Universal Healthcare (Medicare)', desc: 'Free medical treatment in public hospitals, subsidized GP visits and PBS prescription medicines from day one of PR.' },
      { title: 'High Earning Potential', desc: 'World’s highest minimum wage ($24.10/hr) with median professional salaries exceeding AUD $95,000/year.' },
      { title: 'Free Quality Education', desc: 'Free government schooling for dependent children and subsidized higher education fees under Commonwealth Support.' },
      { title: 'Direct PR & Citizenship', desc: 'Unrestricted rights to live and work anywhere, leading to Australian citizenship and top-tier passport after 4 years.' },
      { title: 'World-Class Lifestyle & Safety', desc: 'Consistently ranked among the world’s most liveable countries with clean air, sunny climate, and safe cities.' },
      { title: 'Superannuation & Security', desc: 'Mandatory 11.5% employer-paid superannuation retirement fund on top of your standard base salary.' },
    ],
    pathways: [
      {
        name: 'Subclass 189 (Skilled Independent PR)',
        desc: 'Direct, independent Permanent Residency without employer or state sponsorship. Settle anywhere in Australia.',
        req: '65+ Points (Competitive cutoff varies by ANZSCO)',
        badge: 'Highest Recommended Match',
      },
      {
        name: 'Subclass 190 (Skilled Nominated PR)',
        desc: 'State/Territory nominated Permanent Residency. Awards +5 bonus points with a 2-year state settlement commitment.',
        req: '60+ Points (+5 State Points = 65 PR Qualified)',
      },
      {
        name: 'Subclass 491 (Skilled Work Regional)',
        desc: '5-year provisional regional pathway. Awards +15 bonus points, leading to direct Permanent Residency (Subclass 191) after 3 years.',
        req: '50+ Points (+15 Regional Points = 65 Qualified)',
      },
    ],
    advantageIntro:
      'LEAMSS (Ladhani Education & Migration Services) is India’s premier Australian migration consultancy operating since 2024. We provide statutory migration advisory with total legal transparency.',
    advantageCards: [
      { title: '100% Refund Guarantee', desc: 'India’s first protection policy. Full refund on professional fees if your skills assessment is negative due to verified factors.' },
      { title: 'Licensed Migration Network', desc: 'Official licensed migration agents ensuring 100% compliance with statutory immigration laws.' },
      { title: '10+ Years & 4.9★ Ratings', desc: 'Over 10,000 successful Australian visa and skills assessment outcomes processed with 100% audit integrity.' },
      { title: 'Transparent Milestone Fees', desc: 'Stage-wise milestone payments tied strictly to tangible outcomes (Skills Assessment, EOI, Visa Lodgement).' },
      { title: 'Dedicated Australian Case Officer', desc: 'Personalized 1-on-1 documentation support, CDR / RPL writing guidance, and direct state nomination representation.' },
      { title: 'Australian Settlement Support', desc: 'Assistance with Tax File Number (TFN), Australian bank account opening, Medicare enrolment, and arrival orientation.' },
    ],
    roadmapTitle: 'Your 5-Stage Australian Immigration Roadmap',
    roadmap: [
      { stage: 'Stage 1', title: 'Profile Audit', desc: 'Document verification & ANZSCO occupation code alignment.' },
      { stage: 'Stage 2', title: 'Skills Assessment', desc: 'Lodgement with assessing authority (ACS / EA / VETASSESS / TRA).' },
      { stage: 'Stage 3', title: 'SkillSelect EOI & State Nomination', desc: 'Expression of Interest & State Nomination filing.' },
      { stage: 'Stage 4', title: 'Visa Application', desc: 'Formal PR visa filing (Subclass 189/190/491) after receiving invitation.' },
      { stage: 'Stage 5', title: 'PR Grant & Settle', desc: 'Permanent Residency grant, Medicare & TFN setup, and relocation.' },
    ],
  },
  CA: {
    name: 'Canada',
    flag: '🇨🇦',
    passMark: 67,
    maxScore: 100,
    whyIntro:
      'Canada is globally celebrated for its welcoming multicultural environment, universal healthcare, free K-12 schooling, thriving tech & healthcare industries, and fast Express Entry permanent residency pathways.',
    whyCards: [
      { title: 'Medicare Universal Healthcare', desc: 'Free comprehensive healthcare coverage funded through taxes with no out-of-pocket costs for hospital care and doctors.' },
      { title: 'Lucrative Tech & Industry Hubs', desc: 'Strong economic growth in Toronto, Vancouver, Calgary, and Montreal with median skilled salaries of CAD $85,000–$120,000+.' },
      { title: 'Fast-Track Express Entry PR', desc: 'Express Entry offers one of the fastest PR visa turnaround times in the world (as fast as 6 months from ITA).' },
      { title: 'Canada Child Benefit (CCB)', desc: 'Generous monthly tax-free government payments provided to eligible families for each child under 18 years of age.' },
      { title: 'World-Class Free Education', desc: 'Free public schooling from kindergarten through Grade 12 and domestic tuition fees at top Canadian universities.' },
      { title: 'Canadian Citizenship in 3 Years', desc: 'Eligible to apply for Canadian Citizenship and a Canadian passport after just 3 years (1,095 days) of PR residence.' },
    ],
    pathways: [
      {
        name: 'Federal Skilled Worker Program (FSWP)',
        desc: 'Primary Express Entry pathway for foreign skilled professionals scoring 67+ FSWP selection points.',
        req: '67+ FSWP Points + Competitive CRS Score',
        badge: 'Highest Recommended Match',
      },
      {
        name: 'Provincial Nominee Program (PNP)',
        desc: 'Provincial nomination grants +600 CRS points, guaranteeing an Invitation to Apply in the next Express Entry draw.',
        req: '67+ Points + Active Express Entry Profile',
      },
      {
        name: 'Category-Based Express Entry Draws',
        desc: 'Targeted draws for STEM, Healthcare, Trades, Transport, and French-language proficiency.',
        req: 'Eligible NOC TEER Experience',
      },
    ],
    advantageIntro:
      'LEAMSS (Ladhani Education & Migration Services) provides premier Canadian immigration consulting since 2024. We guide you through ECA, Express Entry, and Provincial Nominations with full compliance.',
    advantageCards: [
      { title: '100% Refund Guarantee', desc: 'Full refund on professional fees if your preliminary credential assessment fails on verified grounds.' },
      { title: 'Licensed RCIC & CICC Network', desc: 'Representation in strict compliance with the College of Immigration and Citizenship Consultants (CICC) framework.' },
      { title: '10+ Years & 4.9★ Reviews', desc: 'Proven expertise with thousands of successful Canada Express Entry profile lodgements and PNP nominations.' },
      { title: 'Transparent Milestone Fees', desc: 'Stage-wise milestone payments aligned strictly with deliverables (ECA, Express Entry Pool, PNP & e-APR Filing).' },
      { title: 'Dedicated Canadian Case Officer', desc: '1-on-1 assistance with NOC TEER alignment, employer reference letter drafting, and provincial nomination strategy.' },
      { title: 'Canadian Settlement Guidance', desc: 'Pre-landing & arrival support including Social Insurance Number (SIN) guidance, Canadian banking, and health cards.' },
    ],
    roadmapTitle: 'Your 5-Stage Canadian Immigration Roadmap',
    roadmap: [
      { stage: 'Stage 1', title: 'Profile & NOC Audit', desc: 'Educational review & NOC TEER 0/1/2/3 classification alignment.' },
      { stage: 'Stage 2', title: 'ECA & Language', desc: 'Credential Assessment (WES/ICAS/IQAS) & IELTS/CELPIP test.' },
      { stage: 'Stage 3', title: 'Express Entry & PNP', desc: 'Express Entry profile submission & Provincial Nomination applications.' },
      { stage: 'Stage 4', title: 'ITA & e-APR', desc: 'Full permanent residence filing with IRCC within 60 days of ITA.' },
      { stage: 'Stage 5', title: 'COPR & Land', desc: 'Confirmation of Permanent Residence (COPR) & Canadian PR card.' },
    ],
  },
  NZ: {
    name: 'New Zealand',
    flag: '🇳🇿',
    passMark: 6,
    maxScore: 6,
    whyIntro:
      'New Zealand is internationally famous for its pristine natural beauty, unbeatable work-life balance, high safety, excellent public services, and progressive Skilled Migrant Category (SMC 6-Points) residence visa.',
    whyCards: [
      { title: 'Ultimate Work-Life Balance', desc: 'Consistently ranked #1 globally for work-life harmony, generous 4-week annual leave, and family-first culture.' },
      { title: 'Comprehensive Public Healthcare', desc: 'Subsidized state-funded healthcare system covering emergencies, hospitalization, and maternity care.' },
      { title: 'Safe & Progressive Nation', desc: 'Consistently ranked as one of the top 3 most peaceful and least corrupt countries on Earth.' },
      { title: 'Green List Fast-Track PR', desc: 'Direct Straight to Residence pathway for Tier 1 Green List roles (IT, Doctors, Engineers, Nurses) with no queues.' },
      { title: 'Free Quality Schooling', desc: 'World-renowned British-model education system with free schooling for children of work visa and residence holders.' },
      { title: 'Trans-Tasman Access', desc: 'NZ Citizens can live, work, and settle indefinitely in Australia with full reciprocal work and residence rights.' },
    ],
    pathways: [
      {
        name: 'Skilled Migrant Category (SMC 6-Points)',
        desc: 'Direct points pathway claiming 3–6 points for qualifications or occupational registration + NZ skilled work.',
        req: '6 Points + Accredited Employer Job Offer',
        badge: 'Highest Recommended Match',
      },
      {
        name: 'Green List Tier 1 (Straight to Residence)',
        desc: 'Direct permanent residence application from offshore or onshore for in-demand occupations.',
        req: 'Green List Tier 1 Role + Job Offer',
      },
      {
        name: 'Green List Tier 2 (Work to Residence)',
        desc: '24-month work-to-residence pathway via Accredited Employer Work Visa (AEWV).',
        req: '24 Months Eligible NZ Work Experience',
      },
    ],
    advantageIntro:
      'LEAMSS (Ladhani Education & Migration Services) provides expert New Zealand migration advice since 2024. We guide you through NZQA comparability, Green List mapping, and SMC residency.',
    advantageCards: [
      { title: '100% Refund Guarantee', desc: 'Full refund on professional fees if your qualification assessment fails based on verified factors.' },
      { title: 'Licensed Advisers (LIA) Network', desc: 'Compliant advisory guided by licensed advisers under the Immigration Advisers Authority (IAA).' },
      { title: '10+ Years & 4.9★ Reviews', desc: 'Extensive track record securing New Zealand Accredited Employer Work Visas (AEWV) and SMC residence grants.' },
      { title: 'Transparent Milestone Fees', desc: 'Clear, stage-wise milestone billing tied directly to NZQA assessment, EOI submission, and resident visa lodgement.' },
      { title: 'Dedicated New Zealand Specialist', desc: '1-on-1 assistance with NZQA International Qualifications Assessment (IQA), CV adaptation, and Green List alignment.' },
      { title: 'New Zealand Settlement Support', desc: 'Post-arrival orientation including IRD tax number registration, New Zealand banking, and healthcare enrolment.' },
    ],
    roadmapTitle: 'Your 5-Stage New Zealand Immigration Roadmap',
    roadmap: [
      { stage: 'Stage 1', title: 'Profile & Green List', desc: 'Qualification pre-assessment & Green List Tier 1/2 eligibility mapping.' },
      { stage: 'Stage 2', title: 'NZQA IQA / Reg.', desc: 'International Qualifications Assessment or NZ professional registration.' },
      { stage: 'Stage 3', title: 'Job Offer & SMC', desc: 'Accredited Employer Work Visa (AEWV) & SMC Expression of Interest.' },
      { stage: 'Stage 4', title: 'ITA & Resident Visa', desc: 'Formal Residence Visa application filing with Immigration New Zealand.' },
      { stage: 'Stage 5', title: 'Resident Visa & Fly', desc: 'Permanent resident visa grant, IRD tax setup, and arrival support.' },
    ],
  },
};

export function hasLeadAssessmentReport(lead) {
  if (!lead) return false;
  return Boolean(
    lead.assessment_report ||
    lead.score_data?.total !== undefined ||
    lead.source === 'eligibility_calculator' ||
    String(lead.message || '').includes('Score:') ||
    String(lead.service_interested || '').includes('Points Assessment')
  );
}

export function normalizeLeadReport(lead) {
  if (!lead) return null;
  const rep = lead.assessment_report || {};
  const scoreData = lead.score_data || {};

  let countryCode = String(rep.country || lead.country_of_interest || lead.country || '').trim().toUpperCase();
  const combinedText = `${countryCode} ${rep.country_name || ''} ${lead.service_interested || ''} ${lead.message || ''}`.toLowerCase();
  if (!COUNTRY_INTELLIGENCE[countryCode]) {
    if (combinedText.includes('new zealand') || countryCode === 'NZ') countryCode = 'NZ';
    else if (combinedText.includes('canada') || countryCode === 'CA') countryCode = 'CA';
    else countryCode = 'AU';
  }

  const intel = COUNTRY_INTELLIGENCE[countryCode];
  let score = rep.score ?? scoreData.total;
  let unit = rep.unit ?? scoreData.unit ?? 'Points';

  if (score === undefined || score === null) {
    const match = String(lead.message || '').match(/Score:\s*(\d+(?:\.\d+)?)\s*([A-Za-z]+)?/i);
    if (match) {
      score = match[1].includes('.') ? parseFloat(match[1]) : parseInt(match[1], 10);
      if (match[2]) unit = match[2];
    } else {
      score = '—';
    }
  }

  const maxScore = rep.max_score ?? scoreData.maxScore ?? intel.maxScore;
  const passMark = rep.pass_mark ?? scoreData.passMark ?? intel.passMark;
  const qualifies = rep.qualifies ?? (typeof score === 'number' && score >= passMark);
  const clientName = rep.client_name || lead.name || 'Valued Client';
  const dateStr =
    rep.date ||
    (lead.created_at
      ? new Date(lead.created_at).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })
      : new Date().toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }));

  const breakdown = (rep.breakdown?.length ? rep.breakdown : scoreData.breakdown) || [];
  const pathways = (rep.pathways?.length ? rep.pathways : intel.pathways) || [];

  const summary =
    rep.summary ||
    `Dear ${clientName}, your profile was evaluated for ${intel.name} skilled migration. Your profile scored a total of ${score} ${unit}. ${
      qualifies
        ? 'You meet the minimum statutory criteria for invitation rounds. Below is your complete parameter breakdown and verified visa pathways.'
        : `You require ${typeof score === 'number' ? Math.max(0, Math.round((passMark - score) * 10) / 10) : 'additional'} more points to meet the statutory pass mark (${passMark} ${unit}).`
    }`;

  return {
    lead,
    clientName,
    clientEmail: rep.client_email || lead.email || '—',
    clientPhone: rep.client_phone || lead.phone || '—',
    leadNumber: lead.lead_number || lead.id?.slice(0, 8) || 'N/A',
    dateStr,
    countryCode,
    countryName: rep.country_name || intel.name,
    flag: rep.country_flag || intel.flag,
    score,
    maxScore,
    passMark,
    unit,
    qualifies,
    summary,
    breakdown,
    pathways,
    intel,
  };
}

export function printLeadAssessmentReport(lead) {
  const norm = normalizeLeadReport(lead);
  if (!norm) return;

  const printWin = window.open('', '_blank');
  if (!printWin) {
    toast.error('Popup blocked. Please allow popups to view/print report.');
    return;
  }

  const rowsHtml =
    norm.breakdown.length > 0
      ? norm.breakdown
          .map(
            (b) => `
          <tr>
            <td style="padding:10px 14px;border-bottom:1px solid #e2e8f0;font-weight:600;color:#1e293b;">${b.label || b.id}</td>
            <td style="padding:10px 14px;border-bottom:1px solid #e2e8f0;color:#475569;">${b.valLabel || b.tag || '—'}</td>
            <td style="padding:10px 14px;border-bottom:1px solid #e2e8f0;text-align:right;font-weight:700;color:#1b4332;">+${b.pts} pts</td>
          </tr>
        `
          )
          .join('')
      : `
        <tr>
          <td style="padding:10px 14px;border-bottom:1px solid #e2e8f0;font-weight:600;color:#1e293b;">Total Points Evaluated</td>
          <td style="padding:10px 14px;border-bottom:1px solid #e2e8f0;color:#475569;">${norm.qualifies ? 'Meets statutory threshold' : 'Additional pathway points recommended'}</td>
          <td style="padding:10px 14px;border-bottom:1px solid #e2e8f0;text-align:right;font-weight:700;color:#1b4332;">${norm.score} ${norm.unit}</td>
        </tr>
      `;

  const whyCardsHtml = norm.intel.whyCards
    .map(
      (c) => `
      <div class="card">
        <div class="card-title">${c.title}</div>
        <div class="card-desc">${c.desc}</div>
      </div>
    `
    )
    .join('');

  const pathwaysHtml = norm.pathways
    .map(
      (p, idx) => `
      <div class="pathway-card ${idx === 0 ? 'pathway-top' : ''}">
        ${idx === 0 ? `<div class="pathway-badge">★ ${p.badge || 'Highest Recommended Match'}</div>` : ''}
        <div class="pathway-title">${p.name}</div>
        <div class="pathway-desc">${p.desc}</div>
        ${p.req ? `<div class="pathway-req">Requirement: ${p.req}</div>` : ''}
      </div>
    `
    )
    .join('');

  const advCardsHtml = norm.intel.advantageCards
    .map(
      (c) => `
      <div class="card">
        <div class="card-title">${c.title}</div>
        <div class="card-desc">${c.desc}</div>
      </div>
    `
    )
    .join('');

  const roadmapHtml = norm.intel.roadmap
    .map(
      (r) => `
      <div class="road-card">
        <div class="road-stage">${r.stage}</div>
        <div class="road-title">${r.title}</div>
        <div class="road-desc">${r.desc}</div>
      </div>
    `
    )
    .join('');

  const statusPillHtml = norm.qualifies
    ? `<span class="pill-pass">✓ Qualifies for Minimum Threshold (Pass Mark: ${norm.passMark} ${norm.unit})</span>`
    : `<span class="pill-warn">Requires ${typeof norm.score === 'number' ? Math.max(0, Math.round((norm.passMark - norm.score) * 10) / 10) : 'additional'} more points to meet pass mark (${norm.passMark} ${norm.unit})</span>`;

  const html = `
    <!DOCTYPE html>
    <html>
    <head>
      <meta charset="utf-8">
      <title>${norm.countryName} Client Assessment Report - ${norm.clientName}</title>
      <style>
        * { box-sizing: border-box; }
        body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; margin: 0; padding: 32px; color: #1e293b; background: #fff; font-size: 13px; line-height: 1.5; }
        .doc-label { font-size: 10px; text-transform: uppercase; letter-spacing: 1.5px; color: #64748b; font-weight: 700; margin-bottom: 6px; }
        h1 { font-family: Georgia, serif; font-size: 24px; margin: 0 0 6px 0; color: #1b4332; }
        .meta { font-size: 12px; color: #475569; padding-bottom: 16px; border-bottom: 1.5px solid #cbd5e1; margin-bottom: 20px; display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px; }
        .section-box { border: 1px solid #cbd5e1; border-radius: 14px; padding: 20px; margin-bottom: 20px; break-inside: avoid; }
        .section-title { font-family: Georgia, serif; font-size: 17px; font-weight: 700; color: #1b4332; margin: 0 0 10px 0; }
        .score-row { display: flex; align-items: center; gap: 16px; flex-wrap: wrap; margin-bottom: 10px; }
        .score-big { font-family: Georgia, serif; font-size: 38px; font-weight: 800; color: #1b4332; line-height: 1; }
        .score-sub { font-size: 15px; font-weight: 600; color: #475569; }
        .pill-pass { display: inline-block; padding: 5px 12px; border-radius: 999px; font-size: 12px; font-weight: 700; background: #dcfce7; color: #166534; }
        .pill-warn { display: inline-block; padding: 5px 12px; border-radius: 999px; font-size: 12px; font-weight: 700; background: #fef3c7; color: #92400e; }
        table { width: 100%; border-collapse: collapse; margin-top: 12px; font-size: 12.5px; }
        th { text-align: left; padding: 10px 14px; background: #f8fafc; color: #475569; font-size: 11px; border-bottom: 1px solid #cbd5e1; }
        .grid-2 { display: grid; grid-template-columns: repeat(2, 1fr); gap: 12px; margin-top: 12px; }
        .grid-3 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-top: 12px; }
        .card { border: 1px solid #e2e8f0; border-radius: 10px; padding: 12px; background: #fafafa; }
        .card-title { font-weight: 700; font-size: 12.5px; color: #0f172a; margin-bottom: 4px; }
        .card-desc { font-size: 11.5px; color: #475569; }
        .pathway-card { border: 1px solid #cbd5e1; border-radius: 12px; padding: 14px; background: #fff; }
        .pathway-top { border: 1.5px solid #c2410c; background: #fffbf7; }
        .pathway-badge { font-size: 10px; font-weight: 700; color: #1b4332; background: #ecfdf5; border: 1px solid #a7f3d0; padding: 2px 8px; border-radius: 999px; display: inline-block; margin-bottom: 6px; }
        .pathway-title { font-weight: 700; font-size: 14px; color: #0f172a; margin-bottom: 4px; }
        .pathway-desc { font-size: 11.5px; color: #475569; }
        .pathway-req { font-size: 11px; font-weight: 700; color: #9a3412; margin-top: 8px; }
        .road-card { border: 1px solid #e2e8f0; border-radius: 10px; padding: 10px; background: #f8fafc; }
        .road-stage { font-size: 10px; font-weight: 800; text-transform: uppercase; color: #c2410c; }
        .road-title { font-weight: 700; font-size: 12px; color: #0f172a; margin-top: 2px; }
        .road-desc { font-size: 11px; color: #475569; margin-top: 2px; }
        .footer { margin-top: 20px; padding-top: 12px; border-top: 1px solid #e2e8f0; font-size: 11px; color: #64748b; display: flex; justify-content: space-between; }
        @media print { body { padding: 16px; } }
      </style>
    </head>
    <body>
      <div class="doc-label">OFFICIAL CLIENT ASSESSMENT REPORT</div>
      <h1>${norm.flag} ${norm.countryName} Immigration Points &amp; Assessment Report</h1>
      <div class="meta">
        <span>Prepared for: <b>${norm.clientName}</b> · Date: <b>${norm.dateStr}</b> · Target: <b>${norm.flag} ${norm.countryName}</b></span>
        <span>Ref: <b>${norm.leadNumber}</b> · ${norm.clientEmail} · ${norm.clientPhone}</span>
      </div>

      <div class="section-box">
        <div class="section-title">Points Eligibility Scorecard</div>
        <div class="score-row">
          <div><span class="score-big">${norm.score}</span> <span class="score-sub">/ ${norm.maxScore} ${norm.unit}</span></div>
          ${statusPillHtml}
        </div>
        <p style="margin: 8px 0 12px 0; color: #334155;">${norm.summary}</p>
        <table>
          <thead>
            <tr>
              <th>Evaluation Parameter</th>
              <th>Selected Qualification / Status</th>
              <th style="text-align:right;">Points Awarded</th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>

      <div class="section-box">
        <div class="section-title">${norm.flag} Why Migrate to ${norm.countryName}?</div>
        <p style="margin: 0 0 8px 0; color: #475569;">${norm.intel.whyIntro}</p>
        <div class="grid-2">${whyCardsHtml}</div>
      </div>

      <div class="section-box">
        <div class="section-title">Recommended Visa Pathways for Your Profile</div>
        <div class="grid-2">${pathwaysHtml}</div>
      </div>

      <div class="section-box">
        <div class="section-title">The LEAMSS Advantage &amp; 100% Refund Protection for ${norm.countryName}</div>
        <p style="margin: 0 0 8px 0; color: #475569;">${norm.intel.advantageIntro}</p>
        <div class="grid-2">${advCardsHtml}</div>
      </div>

      <div class="section-box">
        <div class="section-title">${norm.intel.roadmapTitle}</div>
        <div class="grid-3">${roadmapHtml}</div>
      </div>

      <div class="footer">
        <span>LEAMSS (Ladhani Education &amp; Migration Services) · Confidential Client Report</span>
        <span>${norm.clientName} · ${norm.dateStr}</span>
      </div>
    </body>
    </html>
  `;

  printWin.document.open();
  printWin.document.write(html);
  printWin.document.close();
  printWin.focus();
  setTimeout(() => { printWin.print(); }, 350);
}

export default function ClientAssessmentReportModal({ open, lead, onClose }) {
  const norm = normalizeLeadReport(lead);

  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="max-w-4xl max-h-[90vh] overflow-y-auto p-0 border-0 shadow-2xl" data-testid="client-assessment-report-modal">
        {norm && (
          <div className="bg-white rounded-2xl overflow-hidden border border-slate-200">
            {/* Top Header */}
            <div className="bg-[#1b4332] text-white p-6">
              <div className="flex items-start justify-between flex-wrap gap-3">
                <div>
                  <span className="text-[10px] uppercase font-bold tracking-widest text-emerald-300 bg-emerald-950/60 px-2.5 py-0.5 rounded-full inline-block mb-2">
                    Official Client Assessment Report
                  </span>
                  <h3 className="text-xl md:text-2xl font-bold flex items-center gap-2">
                    <span>{norm.flag}</span> {norm.countryName} Immigration Points &amp; Assessment Report
                  </h3>
                  <p className="text-xs text-emerald-100 mt-1.5">
                    Prepared for: <b className="text-white">{norm.clientName}</b> · Date: <b className="text-white">{norm.dateStr}</b> · Target: <b className="text-white">{norm.flag} {norm.countryName}</b> · Ref: <b className="text-white">{norm.leadNumber}</b>
                  </p>
                </div>
                <Button
                  size="sm"
                  className="bg-[#2a777a] hover:bg-[#205d60] text-white font-semibold text-xs h-9 px-3.5 shadow-sm"
                  onClick={() => printLeadAssessmentReport(lead)}
                  data-testid="report-modal-download-btn"
                >
                  <Download className="h-3.5 w-3.5 mr-1.5" /> Download Report (PDF)
                </Button>
              </div>
            </div>

            <div className="p-6 space-y-6 bg-slate-50/40">
              {/* Section 1: Points Eligibility Scorecard */}
              <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
                <div className="flex items-center justify-between flex-wrap gap-3">
                  <div>
                    <div className="text-xs font-bold uppercase tracking-wider text-slate-500 mb-1">Points Eligibility Scorecard</div>
                    <div className="text-4xl font-extrabold text-[#1b4332] flex items-baseline gap-2">
                      {norm.score}
                      <span className="text-base font-semibold text-slate-400">/ {norm.maxScore} {norm.unit}</span>
                    </div>
                  </div>
                  <div>
                    {norm.qualifies ? (
                      <Badge className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-bold bg-emerald-100 text-emerald-800 border border-emerald-300">
                        <CheckCircle className="h-4 w-4 text-emerald-600" />
                        Qualifies for Minimum Threshold (Pass Mark: {norm.passMark} {norm.unit})
                      </Badge>
                    ) : (
                      <Badge className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-bold bg-amber-100 text-amber-900 border border-amber-300">
                        <AlertTriangle className="h-4 w-4 text-amber-700" />
                        Requires {typeof norm.score === 'number' ? Math.max(0, Math.round((norm.passMark - norm.score) * 10) / 10) : 'additional'} more points (Pass Mark: {norm.passMark} {norm.unit})
                      </Badge>
                    )}
                  </div>
                </div>

                <p className="text-sm text-slate-700 leading-relaxed bg-slate-50 p-3.5 rounded-xl border border-slate-100">
                  {norm.summary}
                </p>

                {norm.breakdown.length > 0 ? (
                  <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
                    <table className="w-full text-sm">
                      <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 text-xs">
                        <tr>
                          <th className="text-left p-3 font-semibold">Evaluation Parameter</th>
                          <th className="text-left p-3 font-semibold">Selected Qualification / Status</th>
                          <th className="text-right p-3 font-semibold">Points Awarded</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {norm.breakdown.map((item, idx) => (
                          <tr key={idx} className="hover:bg-slate-50/70">
                            <td className="p-3 font-medium text-slate-800">{item.label || item.id}</td>
                            <td className="p-3 text-slate-600">{item.valLabel || item.tag || '—'}</td>
                            <td className="p-3 text-right font-bold text-[#1b4332]">+{item.pts} pts</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <div className="rounded-xl border border-slate-200 p-4 bg-slate-50 text-slate-600 text-xs space-y-1">
                    <p className="font-semibold text-slate-800">
                      Recorded Total Score: <span className="text-[#1b4332]">{norm.score} {norm.unit}</span>
                    </p>
                    {lead?.message && <p className="text-slate-600">{lead.message}</p>}
                  </div>
                )}
              </div>

              {/* Section 2: Why Migrate to [Country]? */}
              <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
                <h4 className="font-bold text-slate-900 text-base flex items-center gap-2">
                  <span>{norm.flag}</span> Why Migrate to {norm.countryName}?
                </h4>
                <p className="text-xs text-slate-600 leading-relaxed">{norm.intel.whyIntro}</p>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  {norm.intel.whyCards.map((c) => (
                    <div key={c.title} className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/60">
                      <p className="font-semibold text-xs text-slate-900">{c.title}</p>
                      <p className="text-xs text-slate-600 mt-1 leading-relaxed">{c.desc}</p>
                    </div>
                  ))}
                </div>
              </div>

              {/* Section 3: Recommended Visa Pathways */}
              <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
                <h4 className="font-bold text-slate-900 text-base flex items-center gap-2">
                  <Sparkles className="h-4 w-4 text-emerald-700" /> Recommended Visa Pathways for Your Profile
                </h4>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  {norm.pathways.map((pw, i) => (
                    <div
                      key={i}
                      className={`p-4 rounded-xl border ${
                        i === 0 ? 'border-orange-400 bg-orange-50/30' : 'border-slate-200 bg-slate-50/50'
                      }`}
                    >
                      {i === 0 && (
                        <span className="inline-flex items-center gap-1 text-[10px] font-bold text-[#1b4332] bg-emerald-50 border border-emerald-200 px-2 py-0.5 rounded-full mb-2">
                          <Star className="h-3 w-3 text-amber-500 fill-amber-500" /> {pw.badge || 'Highest Recommended Match'}
                        </span>
                      )}
                      <h5 className="font-bold text-sm text-slate-900">{pw.name}</h5>
                      <p className="text-xs text-slate-600 mt-1 leading-relaxed">{pw.desc}</p>
                      {pw.req && (
                        <p className="mt-2 text-[11px] font-bold text-orange-800">
                          Requirement: {pw.req}
                        </p>
                      )}
                    </div>
                  ))}
                </div>
              </div>

              {/* Section 4: The LEAMSS Advantage & 100% Refund Protection */}
              <div className="rounded-2xl border border-emerald-200/80 bg-emerald-50/30 p-5 space-y-3">
                <h4 className="font-bold text-slate-900 text-base flex items-center gap-2">
                  <Shield className="h-4 w-4 text-[#1b4332]" /> The LEAMSS Advantage &amp; 100% Refund Protection for {norm.countryName}
                </h4>
                <p className="text-xs text-slate-600 leading-relaxed">{norm.intel.advantageIntro}</p>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  {norm.intel.advantageCards.map((c) => (
                    <div key={c.title} className="p-3.5 rounded-xl border border-slate-200 bg-white">
                      <p className="font-semibold text-xs text-slate-900">{c.title}</p>
                      <p className="text-xs text-slate-600 mt-1 leading-relaxed">{c.desc}</p>
                    </div>
                  ))}
                </div>
              </div>

              {/* Section 5: 5-Stage Immigration Roadmap */}
              <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
                <h4 className="font-bold text-slate-900 text-base flex items-center gap-2">
                  <Map className="h-4 w-4 text-[#1b4332]" /> {norm.intel.roadmapTitle}
                </h4>
                <div className="grid grid-cols-1 sm:grid-cols-3 md:grid-cols-5 gap-2.5">
                  {norm.intel.roadmap.map((r) => (
                    <div key={r.stage} className="p-3 rounded-xl border border-slate-200 bg-slate-50/70">
                      <p className="text-[10px] font-extrabold uppercase tracking-wider text-orange-700">{r.stage}</p>
                      <p className="text-xs font-bold text-slate-900 mt-1">{r.title}</p>
                      <p className="text-[11px] text-slate-600 mt-1 leading-snug">{r.desc}</p>
                    </div>
                  ))}
                </div>
              </div>

              {/* Footer */}
              <div className="pt-3 border-t border-slate-200 flex items-center justify-between flex-wrap gap-2 text-xs text-slate-500">
                <div>
                  Contact: <b className="text-slate-700">{norm.clientEmail}</b> · <b className="text-slate-700">{norm.clientPhone}</b>
                </div>
                <div className="flex items-center gap-2">
                  <Button variant="outline" size="sm" onClick={onClose}>
                    Close
                  </Button>
                  <Button
                    size="sm"
                    className="bg-[#2a777a] hover:bg-[#205d60] text-white font-semibold"
                    onClick={() => printLeadAssessmentReport(lead)}
                  >
                    <Download className="h-3.5 w-3.5 mr-1.5" /> Print / Save PDF
                  </Button>
                </div>
              </div>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
