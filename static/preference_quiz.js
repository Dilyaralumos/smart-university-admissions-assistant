const financingOptions =
    document.querySelectorAll(
        'input[name="financing_plan"]'
    );

const budgetQuestion =
    document.getElementById("budgetQuestion");

const budgetInput =
    document.getElementById("budget");


financingOptions.forEach(option => {

    option.addEventListener("change", function () {

        if (
            this.value === "paid" ||
            this.value === "both"
        ) {

            budgetQuestion.classList.remove("hidden");

        } else {

            budgetQuestion.classList.add("hidden");
            budgetInput.value = "";

        }

        updateProgress();
    });

});


const subjectCheckboxes =
    document.querySelectorAll(
        'input[name="favorite_subjects"]'
    );


subjectCheckboxes.forEach(checkbox => {

    checkbox.addEventListener("change", function () {

        const selected =
            document.querySelectorAll(
                'input[name="favorite_subjects"]:checked'
            );

        if (selected.length > 3) {

            this.checked = false;

            alert(
                "You can select up to 3 subjects."
            );

        }

        updateProgress();

    });

});


const allRadios =
    document.querySelectorAll(
        'input[type="radio"]'
    );


allRadios.forEach(radio => {

    radio.addEventListener(
        "change",
        updateProgress
    );

});


function updateProgress() {

    let completed = 0;

    if (
        document.querySelector(
            'input[name="interest_area"]:checked'
        )
    ) {
        completed++;
    }

    if (
        document.querySelectorAll(
            'input[name="favorite_subjects"]:checked'
        ).length > 0
    ) {
        completed++;
    }

    if (
        document.querySelector(
            'input[name="preferred_activity"]:checked'
        )
    ) {
        completed++;
    }

    if (
        document.querySelector(
            'input[name="career_priority"]:checked'
        )
    ) {
        completed++;
    }

    if (
        document.querySelector(
            'input[name="financing_plan"]:checked'
        )
    ) {
        completed++;
    }


    const percent =
        (completed / 5) * 100;


    document.getElementById(
        "progressFill"
    ).style.width =
        percent + "%";


    document.getElementById(
        "progressText"
    ).textContent =
        completed + " of 5 completed";

}


const form =
    document.getElementById(
        "preferenceQuizForm"
    );


form.addEventListener(
    "submit",
    function (event) {

        event.preventDefault();


        const interest =
            document.querySelector(
                'input[name="interest_area"]:checked'
            );


        const subjects =
            document.querySelectorAll(
                'input[name="favorite_subjects"]:checked'
            );


        const activity =
            document.querySelector(
                'input[name="preferred_activity"]:checked'
            );


        const career =
            document.querySelector(
                'input[name="career_priority"]:checked'
            );


        const financing =
            document.querySelector(
                'input[name="financing_plan"]:checked'
            );


        if (
            !interest ||
            subjects.length === 0 ||
            !activity ||
            !career ||
            !financing
        ) {

            alert(
                "Please answer all questions before completing the quiz."
            );

            return;
        }


        if (
            (
                financing.value === "paid" ||
                financing.value === "both"
            )
            &&
            budgetInput.value.trim() === ""
        ) {

            alert(
                "Please enter your tuition budget."
            );

            return;
        }


        alert(
            "Quiz completed successfully!"
        );

    }
);