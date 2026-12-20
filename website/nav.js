// Close the mobile burger menu after choosing a link.
document.querySelectorAll('.nav-links a').forEach(function (a) {
  a.addEventListener('click', function () {
    var c = document.getElementById('nav-toggle');
    if (c) c.checked = false;
  });
});
