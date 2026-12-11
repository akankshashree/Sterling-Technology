/* Sterling AI Academy — Interactive UI Helpers */
document.addEventListener('DOMContentLoaded', () => {
    // 1. Mobile Sidebar Toggle
    const sidebar = document.getElementById('appSidebar');
    const backdrop = document.getElementById('sidebarBackdrop');
    const toggleBtn = document.getElementById('sidebarToggleBtn');

    function closeSidebar() {
        sidebar?.classList.remove('show');
        backdrop?.classList.remove('show');
    }

    toggleBtn?.addEventListener('click', () => {
        sidebar?.classList.toggle('show');
        backdrop?.classList.toggle('show');
    });
    backdrop?.addEventListener('click', closeSidebar);

    // 2. Confirmation Modal for destructive/approval actions
    const confirmModalEl = document.getElementById('sterlingConfirmModal');
    const confirmMsgEl = document.getElementById('sterlingConfirmMessage');
    const confirmProceedBtn = document.getElementById('sterlingConfirmProceed');
    let pendingForm = null;

    if (confirmModalEl && window.bootstrap) {
        const bsModal = new bootstrap.Modal(confirmModalEl);
        document.querySelectorAll('form[data-confirm]').forEach((form) => {
            form.addEventListener('submit', (e) => {
                if (form.dataset.confirmed === 'true') return;
                e.preventDefault();
                pendingForm = form;
                confirmMsgEl.textContent = form.dataset.confirm || 'Are you sure you want to continue?';
                bsModal.show();
            });
        });

        confirmProceedBtn?.addEventListener('click', () => {
            if (pendingForm) {
                pendingForm.dataset.confirmed = 'true';
                bsModal.hide();
                pendingForm.submit();
            }
        });
    }

    // 3. Loading state on form submit to prevent double-clicks
    document.querySelectorAll('form:not([data-no-loader])').forEach((form) => {
        form.addEventListener('submit', () => {
            if (form.dataset.confirm && form.dataset.confirmed !== 'true') return;
            const btn = form.querySelector('button[type="submit"]:not([data-no-disable])');
            if (btn && !btn.disabled) {
                btn.disabled = true;
                const orig = btn.innerHTML;
                btn.dataset.origHtml = orig;
                btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1" role="status" aria-hidden="true"></span> Processing...';
            }
        });
    });

    // 4. Geolocation capture for Attendance Check-in
    const geoBtn = document.getElementById('captureLocationBtn');
    if (geoBtn) {
        geoBtn.addEventListener('click', () => {
            const statusEl = document.getElementById('geoStatusText');
            const latInput = document.getElementById('checkInLat');
            const lngInput = document.getElementById('checkInLng');
            const locInput = document.getElementById('checkInLocationText');
            if (!navigator.geolocation) {
                if (statusEl) statusEl.textContent = 'Geolocation is not supported by your browser.';
                return;
            }
            if (statusEl) statusEl.textContent = 'Fetching GPS coordinates...';
            navigator.geolocation.getCurrentPosition(
                (pos) => {
                    const lat = pos.coords.latitude.toFixed(6);
                    const lng = pos.coords.longitude.toFixed(6);
                    if (latInput) latInput.value = lat;
                    if (lngInput) lngInput.value = lng;
                    if (locInput && !locInput.value) {
                        locInput.value = `GPS: ${lat}, ${lng}`;
                    }
                    if (statusEl) statusEl.textContent = `Location captured (${lat}, ${lng})`;
                },
                () => {
                    if (statusEl) statusEl.textContent = 'Unable to get GPS location. You may type your location manually.';
                },
                { timeout: 8000 }
            );
        });
    }

    // 5. Leave half-day toggle
    const halfDayCheck = document.getElementById('id_is_half_day');
    const halfDayPeriodWrap = document.getElementById('id_half_day_period')?.closest('p');
    const toDateInput = document.getElementById('id_to_date');
    const fromDateInput = document.getElementById('id_from_date');
    function syncHalfDayUI() {
        if (!halfDayCheck) return;
        if (halfDayPeriodWrap) {
            halfDayPeriodWrap.style.display = halfDayCheck.checked ? '' : 'none';
        }
        if (halfDayCheck.checked && fromDateInput && toDateInput && fromDateInput.value) {
            toDateInput.value = fromDateInput.value;
        }
    }
    if (halfDayCheck) {
        halfDayCheck.addEventListener('change', syncHalfDayUI);
        fromDateInput?.addEventListener('change', () => {
            if (halfDayCheck.checked && toDateInput) toDateInput.value = fromDateInput.value;
        });
        syncHalfDayUI();
    }
});
