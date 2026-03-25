const QUESTIONS_JSON_PATH = "output/2025A_FE-A_Questions/questions.json";

const questionsList = document.getElementById("questionsList");
const searchInput = document.getElementById("searchInput");
const imagesOnlyCheckbox = document.getElementById("imagesOnly");
const resultCount = document.getElementById("resultCount");
const questionTemplate = document.getElementById("questionTemplate");

let allQuestions = [];

function normalizeText(text) {
  return String(text || "")
    .toLowerCase()
    .replace(/\s+/g, " ")
    .trim();
}

function getQuestionSearchText(question) {
  const optionText = (question.options || [])
    .map((option) => `${option.label || ""} ${option.text || ""}`)
    .join(" ");

  const tableText = (question.tables || [])
    .flatMap((table) => (Array.isArray(table.data) ? table.data : []))
    .flatMap((row) => (Array.isArray(row) ? row : []))
    .map((cell) => String(cell || ""))
    .join(" ");

  return normalizeText(`${question.question || ""} ${optionText} ${tableText}`);
}

function getQuestionImages(question) {
  return Array.isArray(question.images) ? question.images : [];
}

function getQuestionTables(question) {
  return Array.isArray(question.tables) ? question.tables : [];
}

function hasVisualAssets(question) {
  return getQuestionImages(question).length > 0 || getQuestionTables(question).length > 0;
}

function createTablePreview(table, questionNumber, tableIndex) {
  const wrapper = document.createElement("div");
  wrapper.className = "table-preview";

  const heading = document.createElement("p");
  const rows = Number(table?.rows || 0);
  const cols = Number(table?.cols || 0);
  heading.textContent = `Table ${tableIndex + 1}${rows > 0 && cols > 0 ? ` (${rows}x${cols})` : ""}`;
  wrapper.appendChild(heading);

  if (table?.path) {
    const img = document.createElement("img");
    img.src = table.path;
    img.alt = `Question ${questionNumber} table ${tableIndex + 1}`;
    img.loading = "lazy";
    wrapper.appendChild(img);
  }

  const tableData = Array.isArray(table?.data) ? table.data : [];
  if (tableData.length > 0) {
    const details = document.createElement("details");

    const summary = document.createElement("summary");
    summary.textContent = "Show extracted table text";
    details.appendChild(summary);

    const tableEl = document.createElement("table");
    tableEl.className = "table-data";

    tableData.forEach((row, rowIndex) => {
      const tr = document.createElement("tr");
      const cells = Array.isArray(row) ? row : [];
      cells.forEach((cell) => {
        const cellEl = document.createElement(rowIndex === 0 ? "th" : "td");
        cellEl.textContent = String(cell || "").trim();
        tr.appendChild(cellEl);
      });
      tableEl.appendChild(tr);
    });

    details.appendChild(tableEl);
    wrapper.appendChild(details);
  }

  return wrapper;
}

function createQuestionCard(question) {
  const fragment = questionTemplate.content.cloneNode(true);

  const title = fragment.querySelector(".question-title");
  const pages = fragment.querySelector(".question-pages");
  const text = fragment.querySelector(".question-text");
  const optionsList = fragment.querySelector(".options-list");
  const imagesBlock = fragment.querySelector(".images-block");
  const imagesGrid = fragment.querySelector(".images-grid");
  const imagesHeading = imagesBlock.querySelector("h3");

  title.textContent = `Question ${question.number}`;
  pages.textContent = `Pages: ${(question.pages || []).join(", ") || "N/A"}`;
  text.textContent = question.question || "No question text available.";

  (question.options || []).forEach((option) => {
    const li = document.createElement("li");
    const label = option.label ? `[${option.label}] ` : "";
    li.textContent = `${label}${option.text || ""}`;
    optionsList.appendChild(li);
  });

  const images = getQuestionImages(question);
  const tables = getQuestionTables(question);
  if (images.length > 0 || tables.length > 0) {
    imagesBlock.hidden = false;
    imagesHeading.textContent = "Visuals";

    images.forEach((src, index) => {
      const card = document.createElement("div");
      card.className = "visual-item";

      const img = document.createElement("img");
      img.src = src;
      img.alt = `Question ${question.number} image ${index + 1}`;
      img.loading = "lazy";

      img.addEventListener("error", () => {
        img.alt = `Image failed to load: ${src}`;
      });

      card.appendChild(img);
      imagesGrid.appendChild(card);
    });

    tables.forEach((table, index) => {
      imagesGrid.appendChild(createTablePreview(table, question.number, index));
    });
  }

  return fragment;
}

function renderQuestions(questions) {
  questionsList.innerHTML = "";

  if (!questions.length) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    empty.textContent = "No questions match your filter.";
    questionsList.appendChild(empty);
    resultCount.textContent = "0 question(s)";
    return;
  }

  const fragment = document.createDocumentFragment();
  questions.forEach((question) => fragment.appendChild(createQuestionCard(question)));
  questionsList.appendChild(fragment);

  resultCount.textContent = `${questions.length} question(s)`;
}

function applyFilters() {
  const query = normalizeText(searchInput.value);
  const onlyWithVisuals = imagesOnlyCheckbox.checked;

  const filtered = allQuestions.filter((question) => {
    const matchVisuals = !onlyWithVisuals || hasVisualAssets(question);
    const matchText = !query || getQuestionSearchText(question).includes(query);
    return matchVisuals && matchText;
  });

  renderQuestions(filtered);
}

async function loadQuestions() {
  resultCount.textContent = "Loading...";

  try {
    const response = await fetch(QUESTIONS_JSON_PATH);
    if (!response.ok) {
      throw new Error(`Failed to load JSON (${response.status})`);
    }

    const payload = await response.json();
    allQuestions = Array.isArray(payload.questions) ? payload.questions : [];
    applyFilters();
  } catch (error) {
    questionsList.innerHTML = "";

    const errorBox = document.createElement("div");
    errorBox.className = "empty-state";
    errorBox.textContent = `Could not load ${QUESTIONS_JSON_PATH}. Start a local server and open this page through http://localhost (not file://).`;
    questionsList.appendChild(errorBox);

    resultCount.textContent = "Load failed";
    console.error(error);
  }
}

searchInput.addEventListener("input", applyFilters);
imagesOnlyCheckbox.addEventListener("change", applyFilters);

loadQuestions();
