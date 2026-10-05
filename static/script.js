setTimeout(() => {

    const notifications = document.querySelectorAll(".notification");

    notifications.forEach(notification => {

        notification.style.opacity = "0";
        notification.style.transform = "translateX(-50%) translateY(20px)";

        setTimeout(() => {
            notification.remove();
        }, 500);

    });

}, 5000);

const searchInput = document.getElementById("programSearch");
const searchResults = document.getElementById("searchResults");

console.log("Search input:", searchInput);
console.log("Search results:", searchResults);

if (searchInput) {

    searchInput.addEventListener("input", async function () {

        const query = searchInput.value.trim();

        if (query.length === 0) {
            searchResults.innerHTML = "";
            searchResults.classList.remove("show");
            return;
        }

        try {

            const response = await fetch(
                `/search?query=${encodeURIComponent(query)}`
            );

            const data = await response.json();

            searchResults.innerHTML = "";

            if (data.programs.length === 0) {

                searchResults.innerHTML = `
                    <div class="no-results">
                        Программы не найдены
                    </div>
                `;

            } else {

                data.programs.forEach(program => {

                    const result = document.createElement("a");

                    result.href = "javascript:void(0);";
                    result.className = "search-result";

                    result.innerHTML = `
                        <span class="program-code">
                            ${program.code}
                        </span>

                        <span class="program-name">
                            ${program.name}
                        </span>
                    `;

                    searchResults.appendChild(result);
                });
            }

            searchResults.classList.add("show");

        } catch (error) {

            console.error("Search error:", error);

        }

    });
}