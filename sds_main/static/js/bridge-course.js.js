// Mocking the logged-in student's details
const userProfile = {
    name: localStorage.getItem('userName') || "John Smith",
    grade: localStorage.getItem('userClass') || "10th", // Change to "12th" to see the auto-update
    section: "A"
};

const allCourseData = {
    "10th": {
        "Mathematics": [
            { day: "Day 1", topic: "Algebra Basics", lecture: "L1", video: "https://youtu.be/7WUPTe39fMg?si=TvWTO8ymVnfy_9FK" },
            { day: "Day 2", topic: "Linear Equations", lecture: "L2", video: "https://youtu.be/7WUPTe39fMg?si=TvWTO8ymVnfy_9FK" },
            { day: "Day 3", topic: "Quadratic Equations", lecture: "L3", video: "https://youtu.be/7WUPTe39fMg?si=TvWTO8ymVnfy_9FK" }
        ],
        "Science": [
            { day: "Day 1", topic: "Chemical Reactions", lecture: "L1", video: "https://youtu.be/7WUPTe39fMg?si=TvWTO8ymVnfy_9FK" },
            { day: "Day 2", topic: "Acids and Bases", lecture: "L2", video: "https://youtu.be/7WUPTe39fMg?si=TvWTO8ymVnfy_9FK" }
        ],
        "English": [
            { day: "Day 1", topic: "Grammar Fundamentals", lecture: "L1", video: "https://youtu.be/7WUPTe39fMg?si=TvWTO8ymVnfy_9FK" }
        ],
        "Social Science": [
            { day: "Day 1", topic: "Indian Constitution", lecture: "L1", video: "https://youtu.be/7WUPTe39fMg?si=TvWTO8ymVnfy_9FK" }
        ]
    },
    "12th": {
        "Physics": [
            { day: "Day 1", topic: "Electrostatics", lecture: "L1", video: "https://youtu.be/7WUPTe39fMg?si=TvWTO8ymVnfy_9FK" },
            { day: "Day 2", topic: "Current Electricity", lecture: "L2", video: "https://youtu.be/7WUPTe39fMg?si=TvWTO8ymVnfy_9FK" }
        ],
        "Chemistry": [
            { day: "Day 1", topic: "Solid State", lecture: "L1", video: "https://youtu.be/7WUPTe39fMg?si=TvWTO8ymVnfy_9FK" }
        ],
        "Mathematics": [
            { day: "Day 1", topic: "Relations and Functions", lecture: "L1", video: "https://youtu.be/7WUPTe39fMg?si=TvWTO8ymVnfy_9FK" }
        ],
        "Biology": [
            { day: "Day 1", topic: "Reproduction", lecture: "L1", video: "https://youtu.be/7WUPTe39fMg?si=TvWTO8ymVnfy_9FK" }
        ]
    },
    "8th": {
        "Mathematics": [
            { day: "Day 1", topic: "Rational Numbers", lecture: "L1", video: "https://youtu.be/7WUPTe39fMg?si=TvWTO8ymVnfy_9FK" }
        ],
        "Science": [
            { day: "Day 1", topic: "Matter", lecture: "L1", video: "https://youtu.be/7WUPTe39fMg?si=TvWTO8ymVnfy_9FK" }
        ]
    },
    "9th": {
        "Mathematics": [
            { day: "Day 1", topic: "Number Systems", lecture: "L1", video: "https://youtu.be/7WUPTe39fMg?si=TvWTO8ymVnfy_9FK" }
        ],
        "Science": [
            { day: "Day 1", topic: "Matter in Our Surroundings", lecture: "L1", video: "https://youtu.be/7WUPTe39fMg?si=TvWTO8ymVnfy_9FK" }
        ]
    },
    "11th": {
        "Physics": [
            { day: "Day 1", topic: "Physical World", lecture: "L1", video: "https://youtu.be/7WUPTe39fMg?si=TvWTO8ymVnfy_9FK" }
        ],
        "Chemistry": [
            { day: "Day 1", topic: "Some Basic Concepts", lecture: "L1", video: "https://youtu.be/7WUPTe39fMg?si=TvWTO8ymVnfy_9FK" }
        ]
    }
};

function initModule() {
    // 1. Set student meta info in header
    document.getElementById('studentMeta').innerText = `Grade ${userProfile.grade} - Section ${userProfile.section}`;
    document.querySelector('.user-name').innerText = userProfile.name;
    document.querySelector('.user-avatar').innerText = getInitials(userProfile.name);
    
    // 2. Identify subjects for this student's grade
    const subjects = Object.keys(allCourseData[userProfile.grade]);
    const tabContainer = document.getElementById('subjectTabs');
    tabContainer.innerHTML = '';

    // 3. Create Tabs
    subjects.forEach((subject, index) => {
        const li = document.createElement('li');
        li.className = 'nav-item';
        li.innerHTML = `
            <button class="nav-link ${index === 0 ? 'active' : ''}" 
                    onclick="renderLectures('${subject}', this)">
                ${subject}
            </button>
        `;
        tabContainer.appendChild(li);
    });

    // 4. Initial Load
    renderLectures(subjects[0], tabContainer.querySelector('.active'));
}

function renderLectures(subject, tabElement) {
    // UI Update
    document.querySelectorAll('.nav-link').forEach(btn => btn.classList.remove('active'));
    tabElement.classList.add('active');
    
    const lectures = allCourseData[userProfile.grade][subject] || [];
    document.getElementById('currentSubjectLabel').innerText = `${subject} Lectures`;
    document.getElementById('lessonCount').innerText = `${lectures.length} Lessons`;

    const tableBody = document.getElementById('lectureTable');
    
    if (lectures.length === 0) {
        tableBody.innerHTML = `<tr><td colspan="5" class="text-center py-5 text-muted">No lectures uploaded for this subject yet.</td></tr>`;
        return;
    }

    tableBody.innerHTML = lectures.map(l => `
        <tr>
            <td class="ps-4 fw-bold text-secondary">${l.day}</td>
            <td class="fw-semibold text-dark">${l.topic}</td>
            <td><span class="badge bg-light text-dark border">${l.lecture}</span></td>
            <td>
                <button class="btn btn-sm btn-watch" onclick="playVideo('${l.video}', '${l.topic}')">
                    <i class="bi bi-play-circle-fill me-1"></i> Watch Now
                </button>
            </td>
            <td class="text-end pe-4">
                <button class="btn btn-sm btn-download" onclick="downloadFile('${subject}', '${l.day}', '${l.topic}')">
                    <i class="bi bi-download me-1"></i> Download
                </button>
            </td>
        </tr>
    `).join('');
}

function playVideo(url, title) {
    // Convert various YouTube URL formats to embed format
    let embedUrl = url;
    
    if (url.includes('youtu.be')) {
        // Extract video ID from youtu.be format
        const videoId = url.split('/').pop().split('?')[0];
        embedUrl = `https://www.youtube.com/embed/${videoId}`;
    } else if (url.includes('youtube.com/watch')) {
        // Extract video ID from watch format
        const urlParams = new URL(url).searchParams;
        const videoId = urlParams.get('v');
        embedUrl = `https://www.youtube.com/embed/${videoId}`;
    }
    
    document.getElementById('videoFrame').src = embedUrl + "?autoplay=1";
    document.getElementById('videoTitle').innerText = title;
    new bootstrap.Modal(document.getElementById('videoModal')).show();
}

function downloadFile(subject, day, topic) {
    const fileName = `${subject}_${day.replace(' ', '')}_${topic.replace(' ', '_')}.pdf`;
    alert(`System Behavior: Initiating Secure Download...\nFile: ${fileName}`);
}

// Stop video when modal is closed
document.getElementById('videoModal').addEventListener('hidden.bs.modal', function () {
    document.getElementById('videoFrame').src = "";
    // Reset states when modal is closed
    this.classList.remove('maximized', 'minimized');
    this.querySelector('.modal-dialog').classList.add('video-modal-half');
});

// Maximize/Minimize Functionality
const videoModal = document.getElementById('videoModal');
const btnMaximize = document.getElementById('btnMaximize');
const btnMinimize = document.getElementById('btnMinimize');
const modalDialog = videoModal.querySelector('.modal-dialog');

// Maximize button click handler
btnMaximize.addEventListener('click', function() {
    if (videoModal.classList.contains('maximized')) {
        // Restore from maximized to half screen
        videoModal.classList.remove('maximized');
        modalDialog.classList.add('video-modal-half');
        this.innerHTML = '<i class="bi bi-fullscreen"></i>';
        this.title = 'Maximize';
    } else {
        // Maximize
        videoModal.classList.remove('minimized');
        videoModal.classList.add('maximized');
        modalDialog.classList.remove('video-modal-half');
        this.innerHTML = '<i class="bi bi-fullscreen-exit"></i>';
        this.title = 'Restore';
    }
});

// Minimize button click handler - now goes to half screen
btnMinimize.addEventListener('click', function() {
    videoModal.classList.remove('maximized');
    videoModal.classList.add('minimized');
    modalDialog.classList.remove('video-modal-half');
});

// Reinitialize maximize button when modal is opened
videoModal.addEventListener('shown.bs.modal', function() {
    btnMaximize.innerHTML = '<i class="bi bi-fullscreen"></i>';
    btnMaximize.title = 'Maximize';
    this.classList.remove('maximized', 'minimized');
    modalDialog.classList.add('video-modal-half');
});

function getInitials(name) {
    return name.split(' ').map(n => n[0]).join('').toUpperCase().slice(0, 2);
}

// Check if user is logged in
function checkAuth() {
    const isLoggedIn = localStorage.getItem('isLoggedIn');
    if (!isLoggedIn) {
        window.location.href = 'login.html';
        return false;
    }
    return true;
}

// Logout function
function logout() {
    localStorage.removeItem('userName');
    localStorage.removeItem('userClass');
    localStorage.removeItem('userBoard');
    localStorage.removeItem('isLoggedIn');
    window.location.href = 'login.html';
}

// Add logout click handler
document.querySelector('.logout-icon').addEventListener('click', logout);

// Run
window.onload = function() {
    if (checkAuth()) {
        initModule();
    }
};