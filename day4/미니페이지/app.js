const buttons = document.querySelectorAll(".filters button");
const cards = document.querySelectorAll("#notice-list .card");
const count = document.getElementById("count");

function showCategory(cat) {
  let visible = 0;

  cards.forEach((card) => {
    const match = cat === "전체" || card.dataset.cat === cat;
    card.style.display = match ? "" : "none";
    if (match) visible++;
  });

  count.textContent = "공지 " + visible + "건";
}

buttons.forEach((button) => {
  button.addEventListener("click", () => {
    showCategory(button.dataset.cat);
  });
});

showCategory("전체");
