export type JdBlock =
  | { type: "heading"; text: string }
  | { type: "paragraph"; text: string }
  | { type: "bullets"; items: string[] };

const SECTION_HEADING_RE =
  /^(?:job\s+description|about\s+(?:us|the\s+(?:role|team|company|program|opportunity|position))|overview|role\s+overview|position\s+summary|summary|job\s+summary|responsibilities|key\s+responsibilities|core\s+responsibilities|what\s+you(?:'ll|\s+will)\s+(?:do|bring|gain|learn)|potential\s+projects(?:\s+include)?|qualifications|minimum\s+qualifications|basic\s+qualifications|required\s+qualifications|preferred\s+qualifications|desired\s+qualifications|requirements|minimum\s+requirements|skills(?:\s+(?:&|and)\s+(?:experience|qualifications))?|technical\s+skills|education|experience|benefits(?:\s+(?:&|and)\s+perks)?|compensation(?:\s+(?:&|and)\s+benefits)?|pay\s+(?:range|transparency|information)|salary(?:\s+range)?|location|work\s+location|hours|schedule|job\s+info|additional\s+information|equal\s+opportunity(?:\s+employer)?|who\s+you\s+are|who\s+we\s+are|why\s+join\s+us)\s*:?$/i;

const LIST_SECTION_RE =
  /(?:responsibilities|qualifications|requirements|potential\s+projects|what\s+you(?:'ll|\s+will)|skills|benefits|perks|duties|highlights|include)/i;

const EXPLICIT_BULLET_RE = /^(?:[•●▪◦‣–—\-*]|\uf0b7|\u2022|\u25cf|\u25aa|\u25e6)\s+(.*)$/;

const NOISE_LINE_RE =
  /^(?:skip\s+to\s+main\s+content\.?|top|trending|and\s+\d+\s+more|apply\s+now|save\s+job|share|back\s+to\s+search|page\s+\d+\s+of\s+\d+|\d+\s*\/\s*\d+)$/i;

const PRINT_TIMESTAMP_HEADER_RE =
  /^\d{1,2}\/\d{1,2}\/\d{2,4},\s+\d{1,2}:\d{2}\s*(?:AM|PM)\b/i;

const PRINT_URL_FOOTER_RE = /^https?:\/\/\S+(?:\s+\d+\/\d+)?\s*$/i;

const PARAGRAPH_STARTER_RE =
  /^(?:The\s+|Our\s+|We\s+|At\s+|As\s+(?:a|an|part)\s+|To\s+qualify|In\s+this\s+role|This\s+(?:role|position|internship|program)|Candidates\s+|Applicants\s+|Students\s+|You\s+will\s+)/;

const ACTION_OR_QUAL_STARTER_RE =
  /^(?:Develop|Create|Build|Design|Mine|Analyze|Analyzing|Present|Collaborate|Support|Assist|Lead|Partner|Communicate|Maintain|Identify|Evaluate|Implement|Perform|Conduct|Work|Explore|Research|Apply|Manage|Coordinate|Prepare|Review|Monitor|Optimize|Automate|Translate|Contribute|Deliver|Strong|Proficiency|Proficient|Experience|Knowledge|Ability|Currently|Pursuing|Bachelor|Master|PhD|Minimum|Familiarity|Excellent|Demonstrated|Solid|Understanding|Hands-on|Coursework|Must\s+be|Enrolled|Authorized)\b/;

function cleanLine(raw: string): string {
  // Turn private-use bullet glyph into a real bullet before stripping other PUA icon font chars.
  const withBullets = raw.replace(/^\s*\uf0b7\s*/, "• ");
  const noPua = withBullets.replace(/[\uE000-\uF8FF]/g, " ");
  return noPua.replace(/\s+/g, " ").trim();
}

function isNoiseLine(line: string): boolean {
  if (!line) return false;
  if (NOISE_LINE_RE.test(line)) return true;
  if (PRINT_TIMESTAMP_HEADER_RE.test(line)) return true;
  if (PRINT_URL_FOOTER_RE.test(line)) return true;
  return false;
}

function isSectionHeading(line: string): boolean {
  if (!line || line.length > 75) return false;
  if (SECTION_HEADING_RE.test(line)) return true;
  if (line.endsWith(":") && line.length <= 55 && line.split(" ").length <= 7) {
    return true;
  }
  return false;
}

function estimateWrapWidth(lines: string[]): number {
  const lengths = lines
    .map((l) => l.length)
    .filter((n) => n >= 30)
    .sort((a, b) => a - b);
  if (lengths.length === 0) return 65;
  const p75 = lengths[Math.floor(lengths.length * 0.75)];
  return Math.max(50, Math.min(95, p75));
}

function joinWithSpace(prev: string, next: string): string {
  if (prev.endsWith("-") && !prev.endsWith(" -") && /^[a-z]/.test(next)) {
    return prev.slice(0, -1) + next;
  }
  return `${prev} ${next}`;
}

/**
 * Convert raw pypdf-extracted JD text into clean, readable sections, paragraphs, and bullet lists.
 * Removes browser print-to-PDF footers/icon glyphs and reflows hard column line wraps.
 */
export function formatJdBlocks(rawText: string): JdBlock[] {
  if (!rawText || !rawText.trim()) return [];

  const rawLines = rawText.replace(/\r\n/g, "\n").replace(/\r/g, "\n").split("\n");
  const cleanedLines: string[] = [];

  for (const raw of rawLines) {
    const line = cleanLine(raw);
    if (isNoiseLine(line)) {
      // Preserve a soft break where a page footer was removed so paragraphs don't smash together.
      if (cleanedLines.length > 0 && cleanedLines[cleanedLines.length - 1] !== "") {
        cleanedLines.push("");
      }
      continue;
    }
    cleanedLines.push(line);
  }

  const wrapWidth = estimateWrapWidth(cleanedLines);
  const blocks: JdBlock[] = [];

  let currentParagraph = "";
  let currentParagraphLastLineLen = 0;
  let currentBullets: string[] = [];
  let currentBulletLastLineLen = 0;
  let inListSection = false;
  let sawBlankLine = false;

  const flushParagraph = () => {
    if (currentParagraph.trim()) {
      blocks.push({ type: "paragraph", text: currentParagraph.trim() });
    }
    currentParagraph = "";
    currentParagraphLastLineLen = 0;
  };

  const flushBullets = () => {
    if (currentBullets.length > 0) {
      blocks.push({ type: "bullets", items: currentBullets });
    }
    currentBullets = [];
    currentBulletLastLineLen = 0;
  };

  for (const line of cleanedLines) {
    if (!line) {
      sawBlankLine = true;
      continue;
    }

    // 1. Section headings
    if (isSectionHeading(line)) {
      flushParagraph();
      flushBullets();
      blocks.push({ type: "heading", text: line.replace(/:$/, "") });
      inListSection = LIST_SECTION_RE.test(line);
      sawBlankLine = false;
      continue;
    }

    // 2. Explicit bullet markers (•, -, *, etc.)
    const bulletMatch = line.match(EXPLICIT_BULLET_RE);
    if (bulletMatch) {
      flushParagraph();
      const itemText = bulletMatch[1].trim();
      if (itemText) {
        currentBullets.push(itemText);
        currentBulletLastLineLen = line.length;
      }
      sawBlankLine = false;
      continue;
    }

    // 3. Implicit bullet items inside list-oriented sections (when pypdf stripped CSS disc bullets)
    if (inListSection) {
      const startsNewImplicitBullet =
        currentBullets.length === 0
          ? ACTION_OR_QUAL_STARTER_RE.test(line)
          : (sawBlankLine ||
              currentBulletLastLineLen < wrapWidth * 0.86 ||
              /[.!?]$/.test(currentBullets[currentBullets.length - 1])) &&
            ACTION_OR_QUAL_STARTER_RE.test(line);

      if (startsNewImplicitBullet) {
        flushParagraph();
        currentBullets.push(line);
        currentBulletLastLineLen = line.length;
        sawBlankLine = false;
        continue;
      }

      if (currentBullets.length > 0) {
        // Continuation line of the current bullet item.
        const idx = currentBullets.length - 1;
        currentBullets[idx] = joinWithSpace(currentBullets[idx], line);
        currentBulletLastLineLen = line.length;
        sawBlankLine = false;
        continue;
      }
    } else if (currentBullets.length > 0) {
      // Continuation line of an explicit bullet outside a named list section.
      if (!sawBlankLine && !/[.!?]$/.test(currentBullets[currentBullets.length - 1])) {
        const idx = currentBullets.length - 1;
        currentBullets[idx] = joinWithSpace(currentBullets[idx], line);
        currentBulletLastLineLen = line.length;
        continue;
      }
      flushBullets();
    }

    // 4. Regular paragraph flow with smart paragraph-break detection
    if (!currentParagraph) {
      currentParagraph = line;
      currentParagraphLastLineLen = line.length;
      sawBlankLine = false;
      continue;
    }

    const prevEndedSentence = /[.!?]$/.test(currentParagraph);
    const prevWasShort = currentParagraphLastLineLen < wrapWidth * 0.82;
    const looksLikeNewParagraph =
      sawBlankLine ||
      (prevEndedSentence && prevWasShort) ||
      (prevEndedSentence &&
        currentParagraphLastLineLen < wrapWidth * 0.92 &&
        PARAGRAPH_STARTER_RE.test(line));

    if (looksLikeNewParagraph) {
      flushParagraph();
      currentParagraph = line;
      currentParagraphLastLineLen = line.length;
    } else {
      currentParagraph = joinWithSpace(currentParagraph, line);
      currentParagraphLastLineLen = line.length;
    }
    sawBlankLine = false;
  }

  flushParagraph();
  flushBullets();

  return blocks;
}

export function formatJdPlainText(rawText: string): string {
  return formatJdBlocks(rawText)
    .map((block) => {
      if (block.type === "heading") return `## ${block.text}`;
      if (block.type === "bullets") return block.items.map((item) => `• ${item}`).join("\n");
      return block.text;
    })
    .join("\n\n");
}
