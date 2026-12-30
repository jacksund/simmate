// Keyboard and mouse controls for the mini crossword. Typing never needs the
// server, and letters are saved in the background by htmx.
(function() {
    let direction = "across";

    function getCell(grid, row, column) {
        return grid.querySelector(`input[data-row="${row}"][data-column="${column}"]`);
    }

    function getNeighbor(input, step, wordDirection) {
        const row = Number(input.dataset.row) + (wordDirection === "down" ? step : 0);
        const column = Number(input.dataset.column) + (wordDirection === "across" ? step : 0);
        return getCell(input.closest(".crossword-grid"), row, column);
    }

    function isInWord(input, wordDirection) {
        return Boolean(getNeighbor(input, 1, wordDirection) || getNeighbor(input, -1, wordDirection));
    }

    function getWord(input) {
        let first = input;
        while (getNeighbor(first, -1, direction)) first = getNeighbor(first, -1, direction);
        const cells = [];
        for (let cell = first; cell; cell = getNeighbor(cell, 1, direction)) cells.push(cell);
        return cells;
    }

    function flip() {
        direction = direction === "across" ? "down" : "across";
    }

    // Only switches if the cell is also part of a word in the other direction
    function switchDirection(input) {
        flip();
        if (!isInWord(input, direction)) flip();
        highlight(input);
    }

    // Marks the current word in the grid and its clue in the list
    function highlight(input) {
        const game = input.closest(".crossword");
        game.querySelectorAll(".crossword-active").forEach((e) => e.classList.remove("crossword-active"));
        const word = getWord(input);
        word.forEach((cell) => cell.classList.add("crossword-active"));
        const {row, column} = word[0].dataset;
        const clue = game.querySelector(
            `.crossword-clue[data-direction="${direction}"][data-row="${row}"][data-column="${column}"]`
        );
        if (clue) clue.classList.add("crossword-active");
    }

    document.addEventListener("focusin", (event) => {
        if (!event.target.matches(".crossword-cell")) return;
        if (!isInWord(event.target, direction)) flip();
        event.target.select();
        highlight(event.target);
    });

    document.addEventListener("mousedown", (event) => {
        // clicking the selected cell again switches direction
        const input = event.target;
        if (!input.matches(".crossword-cell") || input !== document.activeElement) return;
        switchDirection(input);
    });

    document.addEventListener("click", (event) => {
        const clue = event.target.closest(".crossword-clue");
        if (!clue) return;
        const cell = getCell(clue.closest(".crossword"), clue.dataset.row, clue.dataset.column);
        if (!cell || cell.disabled) return;
        direction = clue.dataset.direction;
        cell.focus();
        highlight(cell);
    });

    document.addEventListener("input", (event) => {
        const input = event.target;
        if (!input.matches(".crossword-cell")) return;
        input.value = input.value.replace(/[^a-z]/gi, "").slice(-1).toUpperCase();
        input.classList.remove("crossword-wrong");
        const next = getNeighbor(input, 1, direction);
        if (input.value && next) next.focus();
    });

    document.addEventListener("keydown", (event) => {
        const input = event.target;
        if (!input.matches(".crossword-cell")) return;
        const arrows = {
            ArrowLeft: [-1, "across"],
            ArrowRight: [1, "across"],
            ArrowUp: [-1, "down"],
            ArrowDown: [1, "down"],
        };
        if (event.key in arrows) {
            event.preventDefault();
            const [step, arrowDirection] = arrows[event.key];
            const next = getNeighbor(input, step, arrowDirection);
            if (!next) return;
            direction = arrowDirection;
            next.focus();
        } else if (event.key === " ") {
            event.preventDefault();
            switchDirection(input);
        } else if (event.key === "Backspace" && !input.value) {
            const previous = getNeighbor(input, -1, direction);
            if (!previous) return;
            event.preventDefault();
            previous.value = "";
            previous.focus();
            // changes made by a script don't trigger the background save
            previous.dispatchEvent(new Event("input", {bubbles: true}));
        }
    });
})();
